"""Who can see and do what with a paper."""

from flask import g, has_request_context

from config import Config
from models.papers import Paper
from utils import ledger


def organization_id_for_user(user):
    return getattr(user, 'organization_id', None) or Config.ORGANIZATION_ID


def is_organization_admin(user):
    if not user or getattr(user, 'role', 'member') != 'org_admin':
        return False
    if not has_request_context():
        return ledger.has_signed_admin_role(user)
    checked = g.setdefault('checked_admins', {})  # asked several times while building one page
    if user.id not in checked:
        checked[user.id] = ledger.has_signed_admin_role(user)
    return checked[user.id]


def is_owner(user, paper):
    return bool(user and paper and paper.owner_id == str(user.id))


def is_assigned_supervisor(user, paper):
    """The supervisor the author chose, once the author has handed the paper over."""
    return bool(user and paper and getattr(user, 'is_supervisor', False) is True
                and paper.supervisor_id and paper.supervisor_id == str(user.id) and paper.submitted_at)


def can_see(user, paper):
    if not user or not paper or paper.organization_id != organization_id_for_user(user):
        return False
    return is_owner(user, paper) or is_assigned_supervisor(user, paper) or is_organization_admin(user)


def find_paper(user, paper_id):
    """The paper if this person may see it, otherwise None (the same answer as "does not exist")."""
    if not user:
        return None
    paper = Paper.objects(paper_id=paper_id, organization_id=organization_id_for_user(user)).first()
    return paper if can_see(user, paper) else None


def own_papers(user):
    return Paper.objects(organization_id=organization_id_for_user(user), user_id=user.id)


def supervised_papers(user):
    if not getattr(user, 'is_supervisor', False):
        return Paper.objects.none()
    return Paper.objects(organization_id=organization_id_for_user(user), supervisor_id=str(user.id),
                         submitted_at__ne=None)


def supervisors_for(user):
    """People an author can choose from, without the author."""
    from models.users import User
    return User.objects(organization_id=organization_id_for_user(user), is_supervisor=True, is_active=True,
                        id__ne=user.id).order_by('full_name', 'username')
