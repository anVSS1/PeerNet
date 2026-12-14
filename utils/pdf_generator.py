"""The review as a PDF, for printing or sending to a supervisor."""

from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import KeepTogether, ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from agents.reviewer_agent import CRITERIA
from models.consensus import Consensus
from models.human_decisions import HumanDecision
from models.reviews import Review
from utils import ledger
from utils.clock import now
from utils.labels import DECISION, PRIORITY, RECOMMENDATION

INK, QUIET, RULE = colors.HexColor('#1b2430'), colors.HexColor('#56616f'), colors.HexColor('#cfd6dd')


def _fonts():
    """A font that covers accents and Greek letters, when the machine has one."""
    for regular, bold in (('DejaVuSerif.ttf', 'DejaVuSerif-Bold.ttf'), ('georgia.ttf', 'georgiab.ttf'),
                          ('LiberationSerif-Regular.ttf', 'LiberationSerif-Bold.ttf')):
        try:
            pdfmetrics.registerFont(TTFont('Report', regular))
            pdfmetrics.registerFont(TTFont('Report-Bold', bold))
            return 'Report', 'Report-Bold'
        except Exception:
            continue
    return 'Times-Roman', 'Times-Bold'


BODY, BOLD = _fonts()


def _style(name, size, leading, font=BODY, color=INK, before=0, after=4, left=0):
    return ParagraphStyle(name, fontName=font, fontSize=size, leading=leading, textColor=color, spaceBefore=before,
                          spaceAfter=after, leftIndent=left, alignment=TA_LEFT)


STYLES = {
    'title': _style('title', 18, 23, BOLD, after=6),
    'h1': _style('h1', 13, 17, BOLD, before=14, after=5),
    'h2': _style('h2', 10.5, 14, BOLD, before=8, after=3),
    'body': _style('body', 9.5, 14),
    'quiet': _style('quiet', 8.5, 12, color=QUIET),
    'quote': _style('quote', 8.5, 12, color=QUIET, left=10),
}


def paragraph(text, style='body'):
    """All text is escaped: reviews and papers are never trusted as markup."""
    return Paragraph(escape(str(text or '')).replace('\n', '<br/>'), STYLES[style])


def _bullets(items):
    return ListFlowable([ListItem(paragraph(item), leftIndent=12) for item in items], bulletType='bullet',
                        bulletFontSize=6, leftIndent=12)


def _score_table(reviews, consensus):
    head = [''] + list(CRITERIA.values())
    rows = [[review.reviewer_name] + [f'{review.scores.get(name, 0):g}' for name in CRITERIA] for review in reviews]
    rows.append(['Combined'] + [f'{consensus.scores.get(name, 0):g}' for name in CRITERIA])
    table = Table([[paragraph(cell, 'quiet' if i == 0 else 'body') for cell in row]
                   for i, row in enumerate([head] + rows)], colWidths=[52 * mm] + [24 * mm] * len(CRITERIA))
    table.setStyle(TableStyle([
        ('LINEBELOW', (0, 0), (-1, 0), 0.8, INK), ('LINEBELOW', (0, 1), (-1, -2), 0.4, RULE),
        ('LINEABOVE', (0, -1), (-1, -1), 0.8, INK), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 2), ('BOTTOMPADDING', (0, 0), (-1, -1), 2), ('LEFTPADDING', (0, 0), (0, -1), 0)]))
    return table


def build_report(paper) -> BytesIO:
    consensus = Consensus.objects(paper_id=paper.paper_id, version_number=paper.current_version) \
        .order_by('-created_at').first() or Consensus.objects(paper_id=paper.paper_id).order_by('-created_at').first()
    reviews = list(Review.objects(run_id=consensus.run_id).order_by('reviewer_id'))
    decision = HumanDecision.objects(paper_id=paper.paper_id).order_by('-created_at').first()
    check = ledger.verify_paper(paper)

    story = [paragraph('PeerNet review report', 'quiet'), paragraph(paper.title, 'title'),
             paragraph(f"{', '.join(paper.authors or []) or paper.user_id.name}   |   Version {consensus.version_number}"
                       f"   |   {now():%d %B %Y}", 'quiet')]

    story.append(paragraph("Supervisor's decision", 'h1'))
    if decision:
        story += [paragraph(f'{DECISION[decision.decision]} (version {decision.version_number}), '
                            f'by {decision.supervisor_name}, {decision.created_at:%d %B %Y}', 'h2'),
                  paragraph(decision.feedback)]
    else:
        story.append(paragraph('No decision yet. The assessment below was written by AI and is advice only.'))

    story += [paragraph('AI assessment', 'h1'),
              paragraph(f"{RECOMMENDATION[consensus.recommendation]}. Overall score {consensus.scores['overall']:g} "
                        'out of 10.', 'h2'), _score_table(reviews, consensus), Spacer(1, 6)]
    if consensus.written_by == 'statistics':
        story.append(paragraph('The model that combines the reviews did not answer. The scores are averages.'))
    for block in (consensus.assessment or '').split('\n\n'):
        if block.strip():
            story.append(paragraph(block.strip()))
    if consensus.score_reason:
        story.append(paragraph(consensus.score_reason, 'quiet'))
    if consensus.fixes:
        story.append(paragraph('What to change', 'h1'))
        for number, fix in enumerate(consensus.fixes, 1):
            place = f", {fix['section']}" if fix.get('section') else ''
            story.append(KeepTogether([paragraph(f"{number}. {fix['problem']}", 'h2'), paragraph(fix['fix']),
                                       paragraph(f"{PRIORITY[fix['priority']]}{place}", 'quiet')]))
    for title, items in (('Strengths', consensus.strengths), ('Limits', consensus.limits)):
        if items:
            story += [paragraph(title, 'h1'), _bullets(items)]

    story.append(paragraph('Individual AI reviews', 'h1'))
    for review in reviews:
        story += [paragraph(f'{review.reviewer_name} ({review.model})', 'h2'), paragraph(review.summary)]
        for item in list(review.weaknesses) + list(review.strengths):
            where = f" [{item['section']}]" if item.get('section') else ''
            story.append(paragraph(('Strength: ' if 'severity' not in item else 'Weakness: ') + item['point'] + where))
            if item.get('quote'):
                note = '' if item.get('quote_found') else ' (this quote was not found in the paper)'
                story.append(paragraph(f"\u201c{item['quote']}\u201d{note}", 'quote'))

    story += [paragraph('Record', 'h1'),
              paragraph(f"{check['entries']} signed entries. "
                        + ('Nothing was changed since it was recorded.' if check['valid'] else
                           'Warning: ' + '; '.join(error['problem'] for error in check['errors']) + '.'))]

    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm,
                                 bottomMargin=18 * mm, title=f'Review report: {paper.title}', author='PeerNet')

    def footer(canvas, doc):
        canvas.setFont(BODY, 8)
        canvas.setFillColor(QUIET)
        canvas.drawRightString(A4[0] - 20 * mm, 10 * mm, str(doc.page))
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    buffer.seek(0)
    return buffer
