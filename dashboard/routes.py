"""The pages of PeerNet."""

import re
from collections import Counter, OrderedDict

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from mongoengine import Q

from agents.personas import DEFAULT_PANEL, EXPERTISE, PRESETS, TRAITS
from agents.reviewer_agent import CRITERIA
from config import Config
from dashboard.annotate import annotate, follow_up
from models.assessment_runs import AssessmentRun
from models.consensus import Consensus
from models.custom_reviewers import CustomReviewer
from models.human_decisions import HumanDecision
from models.ledger_blocks import LedgerBlock
from models.paper_versions import PaperVersion
from models.papers import DECIDED, Paper
from models.reviews import Review
from models.users import User
from utils import labels, ledger
from utils.access_control import (find_paper, is_assigned_supervisor, is_organization_admin, is_owner,
                                  organization_id_for_user, own_papers, supervised_papers, supervisors_for)
from utils.ai_provider import describe_models, is_test_mode
from utils.auth_middleware import get_current_user, login_required
from utils.clock import now

dashboard_bp = Blueprint('dashboard', __name__)
PAGE_SIZE = 25


def register_template_helpers(app):
    @app.context_processor
    def common():
        user = get_current_user()
        waiting = supervised_papers(user).filter(status='submitted').count() if user and user.is_supervisor else 0
        return {'me': user, 'is_admin': is_organization_admin(user), 'waiting_count': waiting, 'labels': labels,
                'CRITERIA': CRITERIA, 'test_mode': is_test_mode(), 'organization_name': Config.ORGANIZATION_NAME}

    @app.template_filter('day')
    def day(value):
        return f'{value.day} {value:%b %Y}' if value else ''

    @app.template_filter('moment')
    def moment(value):
        return f'{value.day} {value:%b %Y, %H:%M} UTC' if value else ''

    @app.template_filter('score')
    def score(value):
        return f'{value:g}' if isinstance(value, (int, float)) else '\u2013'

    @app.template_filter('paragraphs')
    def paragraphs(value):
        return [part.strip() for part in re.split(r'\n\s*\n', value or '') if part.strip()]


def _admin_only():
    if not is_organization_admin(get_current_user()):
        flash('This page is for administrators.', 'error')
        return redirect(url_for('dashboard.home'))
    return None


# ── Signing in ────────────────────────────────────────────────────
@dashboard_bp.route('/login')
def login_page():
    if get_current_user():
        return redirect(url_for('dashboard.home'))
    target = request.args.get('next', '')
    target = target if re.match(r'^/(?![/\\])[^\\\s]*$', target) else ''  # only pages of this site
    return render_template('login.html', sso=current_app.config['OIDC_ENABLED'], target=target,
                           registration=current_app.config['ALLOW_LOCAL_REGISTRATION'])


@dashboard_bp.route('/register')
def register_page():
    if not current_app.config['ALLOW_LOCAL_REGISTRATION'] or get_current_user():
        return redirect(url_for('dashboard.home'))
    return render_template('register.html')


@dashboard_bp.route('/forgot-password')
def forgot_page():
    return render_template('password.html', mode='forgot', mail=bool(Config.SMTP_HOST))


@dashboard_bp.route('/reset-password')
def reset_page():
    return render_template('password.html', mode='reset')


@dashboard_bp.route('/account')
@login_required
def account():
    return render_template('account.html')


@dashboard_bp.route('/')
def home():
    user = get_current_user()
    if not user:
        session.clear()
        return redirect(url_for('dashboard.login_page'))
    if user.is_supervisor and not own_papers(user).first():
        return redirect(url_for('dashboard.decisions'))
    return redirect(url_for('dashboard.papers'))


# ── Papers ────────────────────────────────────────────────────────
def _latest_consensus(papers):
    """Latest assessment of the current version of each paper."""
    versions = {paper.paper_id: paper.current_version for paper in papers}
    latest = {}
    for consensus in Consensus.objects(paper_id__in=list(versions)).order_by('created_at'):
        if consensus.version_number == versions[consensus.paper_id]:
            latest[consensus.paper_id] = consensus
    return latest


@dashboard_bp.route('/papers')
@login_required
def papers():
    user = get_current_user()
    everyone = is_organization_admin(user) and request.args.get('show') == 'all'
    query = Paper.objects(organization_id=organization_id_for_user(user)) if everyone else own_papers(user)
    search, status = request.args.get('q', '').strip()[:200], request.args.get('status', '')
    if search:
        pattern = re.escape(search)
        query = query.filter(Q(title__iregex=pattern) | Q(authors__iregex=pattern) | Q(abstract__iregex=pattern))
    if status in labels.STATUS:
        query = query.filter(status=status)
    total = query.count()
    page = max(1, request.args.get('page', 1, type=int) or 1)
    found = list(query.order_by('-updated_at').skip((page - 1) * PAGE_SIZE).limit(PAGE_SIZE))
    return render_template('papers.html', papers=found, assessments=_latest_consensus(found), search=search,
                           status=status, everyone=everyone, page=page, pages=max(1, -(-total // PAGE_SIZE)),
                           total=total)


def _panel_choices(user):
    """Everything the reviewer picker needs."""
    people = [{**preset, 'area': EXPERTISE[preset['expertise']][0]} for preset in PRESETS]
    for custom in CustomReviewer.objects(user=user).order_by('name'):
        people.append({'id': str(custom.id), 'name': custom.name, 'custom': True,
                       'area': EXPERTISE[custom.expertise][0],
                       'description': custom.instructions or 'Your own reviewer.'})
    known = {person['id'] for person in people}
    models = describe_models()
    offered = {model['name'] for model in models['reviewers']}
    saved = [item for item in (user.preferences or {}).get('panel', []) if item.get('id') in known]
    chosen = [{'id': item['id'], 'model': item.get('model') if item.get('model') in offered else ''}
              for item in saved] or [{'id': preset, 'model': ''} for preset in DEFAULT_PANEL]
    if not saved and len(offered) > 1:  # spread a first panel over the models that are ready
        ready = [model['name'] for model in models['reviewers'] if model['ready']]
        for number, item in enumerate(chosen):
            item['model'] = ready[number % len(ready)] if ready else ''
    return {'people': people, 'models': models['reviewers'], 'models_ready': models['any_ready'], 'chosen': chosen,
            'minimum': Config.MIN_REVIEWERS, 'maximum': Config.MAX_REVIEWERS, 'vision': models['vision']}


@dashboard_bp.route('/papers/new')
@login_required
def new_paper():
    user = get_current_user()
    last = own_papers(user).filter(supervisor_id__ne=None).order_by('-created_at').first()
    return render_template('new_paper.html', picker=_panel_choices(user), supervisors=list(supervisors_for(user)),
                           last_supervisor=last.supervisor_id if last else None,
                           lookup=Config.ONLINE_LOOKUP_ENABLED)


def _dots(reviews, consensus):
    """Rows for the score chart: where each reviewer stands and where the panel ended."""
    rows = []
    for name, label in CRITERIA.items():
        groups = OrderedDict()
        for review in sorted(reviews, key=lambda r: r.scores.get(name, 0)):
            groups.setdefault(review.scores.get(name), []).append(review.reviewer_name)
        rows.append({'label': label, 'combined': consensus.scores.get(name),
                     'dots': [{'score': score, 'names': names} for score, names in groups.items() if score]})
    return rows


@dashboard_bp.route('/paper/<paper_id>')
@login_required
def paper(paper_id):
    user = get_current_user()
    record = find_paper(user, paper_id)
    if not record:
        flash('This paper does not exist, or you do not have access to it.', 'error')
        return redirect(url_for('dashboard.home'))

    tab = request.args.get('tab', 'assessment')
    tab = tab if tab in ('assessment', 'reviews', 'text', 'versions', 'record') else 'assessment'
    assessments = list(Consensus.objects(paper_id=paper_id).order_by('-created_at'))
    wanted = request.args.get('run')
    consensus = next((c for c in assessments if c.run_id == wanted), None) \
        or next((c for c in assessments if c.version_number == record.current_version), None) \
        or (assessments[0] if assessments else None)
    reviews = list(Review.objects(run_id=consensus.run_id).order_by('reviewer_id')) if consensus else []
    run = AssessmentRun.objects(paper_id=paper_id).order_by('-created_at').first()
    owner = is_owner(user, record)
    supervisor = User.objects(id=record.supervisor_id).first() if record.supervisor_id else None
    decisions = list(HumanDecision.objects(paper_id=paper_id).order_by('-created_at'))

    context = {
        'paper': record, 'tab': tab, 'consensus': consensus, 'reviews': reviews, 'run': run,
        'owner': owner, 'author': record.user_id, 'supervisor': supervisor, 'decisions': decisions,
        'can_decide': is_assigned_supervisor(user, record) and not owner
                      and record.status in ('submitted', *DECIDED),
        'same_version_runs': sum(1 for c in assessments if c.version_number == record.current_version),
        'version_file': PaperVersion.objects(paper_id=paper_id, version_number=record.current_version)
                                    .only('file_name', 'version_number').first(),
        'supervisors': list(supervisors_for(user)) if owner else [],
        'picker': _panel_choices(user) if owner and record.status in ('ready', 'reviewed', *DECIDED) else None,
        'lookup': Config.ONLINE_LOOKUP_ENABLED,
    }
    if tab == 'assessment' and consensus:
        context['dots'] = _dots(reviews, consensus)
    if tab == 'text':
        number = consensus.version_number if consensus else record.current_version
        version = PaperVersion.objects(paper_id=paper_id, version_number=number).first()
        context['annotated'] = annotate(version.outline, reviews) if version else None
        context['text_version'] = number
    if tab == 'versions':
        versions = list(PaperVersion.objects(paper_id=paper_id).order_by('-version_number'))
        latest, decided = {}, {}
        for item in reversed(assessments):
            latest[item.version_number] = item
        for item in reversed(decisions):
            decided[item.version_number] = item
        context.update(versions=versions, version_scores=latest, version_decisions=decided, changes=[])
        if len(versions) > 1 and versions[1].version_number in latest:
            before = Review.objects(run_id=latest[versions[1].version_number].run_id)
            context['changes'] = follow_up(before, versions[0].full_text)
    if tab == 'record':
        context['check'] = ledger.verify_paper(record)
        context['entries'] = list(LedgerBlock.objects(organization_id=record.organization_id, paper_id=paper_id)
                                  .order_by('seq'))
        people = {str(person.id): person.name for person in User.objects(
            id__in=[entry.actor_id for entry in context['entries'] if entry.actor_id])}
        context['people'] = people
    return render_template('paper.html', **context)


# ── Supervisor ────────────────────────────────────────────────────
@dashboard_bp.route('/decisions')
@login_required
def decisions():
    user = get_current_user()
    if not user.is_supervisor:
        flash('This page is for supervisors. An administrator can give you that role.', 'error')
        return redirect(url_for('dashboard.papers'))
    everything = list(supervised_papers(user).order_by('submitted_at'))
    waiting = [item for item in everything if item.status == 'submitted']
    others = sorted((item for item in everything if item.status != 'submitted'),
                    key=lambda item: item.updated_at, reverse=True)[:50]
    return render_template('decisions.html', waiting=waiting, others=others,
                           assessments=_latest_consensus(everything), today=now())


# ── Reviewers ─────────────────────────────────────────────────────
@dashboard_bp.route('/reviewers')
@login_required
def reviewers():
    user = get_current_user()
    custom = [reviewer.to_dict() for reviewer in CustomReviewer.objects(user=user).order_by('name')]
    return render_template('reviewers.html', presets=PRESETS, custom=custom, traits=TRAITS, expertise=EXPERTISE)


# ── Statistics ────────────────────────────────────────────────────
@dashboard_bp.route('/statistics')
@login_required
def statistics():
    user = get_current_user()
    everyone = is_organization_admin(user) and request.args.get('show') == 'all'
    query = Paper.objects(organization_id=organization_id_for_user(user)) if everyone else own_papers(user)
    found = list(query.only('paper_id', 'status', 'created_at', 'current_version'))
    latest = _latest_consensus(found)

    averages = []
    for name, label in CRITERIA.items():
        values = [c.scores[name] for c in latest.values() if name in c.scores]
        averages.append({'label': label, 'value': round(sum(values) / len(values), 1) if values else None})

    today, months = now(), []
    for back in range(11, -1, -1):
        year, month = divmod(today.year * 12 + today.month - 1 - back, 12)
        months.append((year, month + 1))
    per_month = Counter((item.created_at.year, item.created_at.month) for item in found)
    names = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')
    monthly = [{'label': names[month - 1], 'year': year, 'count': per_month[(year, month)]} for year, month in months]

    # Does the AI agree with the supervisors? Compared on the same version.
    agreement = Counter()
    by_version = {}
    ids = [item.paper_id for item in found]
    for consensus in Consensus.objects(paper_id__in=ids).order_by('created_at'):
        by_version[(consensus.paper_id, consensus.version_number)] = consensus.recommendation
    final = {}
    for decision in HumanDecision.objects(paper_id__in=ids).order_by('created_at'):
        final[(decision.paper_id, decision.version_number)] = decision.decision
    for key, decision in final.items():
        if key in by_version:
            agreement[(by_version[key], decision)] += 1
    return render_template('statistics.html', total=len(found), reviewed=len(latest),
                           accepted=sum(1 for item in found if item.status == 'accepted'),
                           waiting=sum(1 for item in found if item.status == 'submitted'),
                           averages=averages, monthly=monthly, most=max([m['count'] for m in monthly] + [1]),
                           agreement=agreement, everyone=everyone)


# ── Administration ────────────────────────────────────────────────
@dashboard_bp.route('/admin')
@login_required
def admin():
    refused = _admin_only()
    if refused:
        return refused
    organization = organization_id_for_user(get_current_user())
    tab = request.args.get('tab', 'people')
    tab = tab if tab in ('people', 'held', 'models', 'record') else 'people'
    held = Paper.objects(organization_id=organization, status='held').order_by('created_at')
    context = {'tab': tab, 'held_count': held.count()}
    if tab == 'people':
        context['people'] = User.objects(organization_id=organization).order_by('full_name', 'username')
    elif tab == 'held':
        context['held'] = list(held)
    elif tab == 'models':
        context['models'] = describe_models()
        context['settings'] = Config
    else:
        context['entry_count'] = LedgerBlock.objects(organization_id=organization).count()
        context['checkpoint_file'] = Config.LEDGER_CHECKPOINT_FILE
        context['deletions'] = list(LedgerBlock.objects(organization_id=organization, event='paper_deleted')
                                    .order_by('-seq')[:100])
        involved = {entry.actor_id for entry in context['deletions']} \
            | {entry.data.get('author') for entry in context['deletions']}
        context['names'] = {str(person.id): person.name for person in User.objects(id__in=list(involved))}
    return render_template('admin.html', **context)
