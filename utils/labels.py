"""The words people see for the codes stored in the database."""

STATUS = {
    'processing': 'Being read', 'error': 'Could not be read', 'held': 'On hold', 'ready': 'Ready for review',
    'reviewing': 'AI review running', 'reviewed': 'AI review done', 'submitted': 'With supervisor',
    'accepted': 'Accepted', 'changes_requested': 'Changes requested', 'rejected': 'Rejected',
    'deleting': 'Being deleted',
}
STATUS_TONE = {
    'error': 'bad', 'held': 'warn', 'accepted': 'good', 'changes_requested': 'warn', 'rejected': 'bad',
    'processing': 'busy', 'reviewing': 'busy', 'submitted': 'info', 'reviewed': 'info', 'deleting': 'bad',
}
RECOMMENDATION = {
    'ready': 'Ready to submit', 'minor_changes': 'Small changes first', 'major_changes': 'Major changes first',
    'not_ready': 'Not ready',
}
DECISION = {'accepted': 'Accepted', 'changes_requested': 'Changes requested', 'rejected': 'Rejected'}
PRIORITY = {'must': 'Needed before submitting', 'should': 'Recommended', 'could': 'Optional'}
SOURCE = {'pdf': 'PDF', 'latex': 'LaTeX', 'text': 'Pasted text', 'arxiv': 'arXiv', 'doi': 'DOI', 'pubmed': 'PubMed'}
EVENT = {
    'version_added': 'Version saved', 'held_for_similarity': 'Held because of similar text',
    'similarity_decision': 'Similar text looked at by an administrator', 'review_started': 'AI review started',
    'review_stopped': 'AI review stopped', 'review_failed': 'AI review failed', 'ai_review': 'AI reviewer finished',
    'ai_assessment': 'AI assessment written', 'submitted_to_supervisor': 'Handed to the supervisor',
    'withdrawn': 'Taken back by the author', 'decision': 'Supervisor decided', 'person_changed': "A person's role changed",
    'paper_deleted': 'Paper deleted by an administrator', 'password_changed': 'Password changed',
    'password_link_created': 'Password link made by an administrator',
}
