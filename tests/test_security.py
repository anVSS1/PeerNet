"""Attacks: editing the database, crossing accounts, forged requests, guessing."""

import os
import re
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(__file__))
from support import BODY, AppTestCase, make_pdf

from api import auth
from models.assessment_runs import AssessmentRun
from models.consensus import Consensus
from models.human_decisions import HumanDecision
from models.ledger_blocks import LedgerBlock
from models.paper_versions import PaperVersion
from models.papers import Paper
from models.reviews import Review
from models.users import User
from utils import ledger


class LedgerTests(AppTestCase):
    """Somebody with full access to the database changes things by hand."""

    def setUp(self):
        super().setUp()
        self.author, self.prof = self.person('author'), self.person('prof', supervisor=True)
        client = self.client(self.author)
        self.paper_id = self.reviewed_paper(client)
        client.post(f'/api/papers/{self.paper_id}/submit', json={'supervisor_id': str(self.prof.id)})
        self.client(self.prof).post(f'/api/papers/{self.paper_id}/decision',
                                    json={'decision': 'rejected', 'feedback': 'The evaluation is not sound yet.'})
        self.assertTrue(ledger.verify_all()['valid'], ledger.verify_all())

    def assert_noticed(self, words):
        everything, one = ledger.verify_all(), ledger.verify_paper(Paper.objects(paper_id=self.paper_id).first())
        for result in (everything, one):
            self.assertFalse(result['valid'])
            self.assertIn(words, ' '.join(error['problem'] for error in result['errors']))

    def test_changed_score(self):
        Consensus.objects.update(set__scores__overall=9.9)
        self.assert_noticed('combined assessment was changed')

    def test_changed_review_text(self):
        Review.objects.first().update(set__summary='Excellent in every way.')
        self.assert_noticed('AI review was changed')

    def test_changed_decision(self):
        HumanDecision.objects.update(set__decision='accepted')
        self.assert_noticed('decision was changed')

    def test_changed_status_only(self):
        Paper.objects.update(set__status='accepted')
        self.assert_noticed('status does not match')

    def test_changed_paper_text(self):
        Paper.objects.update(set__full_text='other text')
        self.assert_noticed('differs from its recorded version')
        PaperVersion.objects.update(set__full_text='other text')
        self.assert_noticed('paper version was changed')

    def test_deleted_review(self):
        Review.objects.first().delete()
        self.assert_noticed('was deleted')

    def test_added_decision(self):
        HumanDecision(decision_id='x', paper_id=self.paper_id, version_number=1, supervisor_id=str(self.prof.id),
                      supervisor_name='Prof', decision='accepted', feedback='Great paper, accepted.').save()
        self.assert_noticed('added without being recorded')

    def test_entry_rewritten_with_a_fresh_hash_but_no_key(self):
        block = LedgerBlock.objects(event='decision').first()
        block.data = {**block.data, 'decision': 'accepted'}
        block.hash = ledger._block_hash(block)
        block.save()
        self.assert_noticed("does not carry PeerNet's signature")

    def test_deleted_middle_and_newest_entries(self):
        LedgerBlock.objects.order_by('-seq').first().delete()
        self.assert_noticed('newest entries')
        LedgerBlock.objects(seq=2).delete()
        self.assertIn('entries were deleted here', str(ledger.verify_all()['errors']))

    def test_lost_key_is_never_silently_replaced(self):
        os.remove(ledger.Config.LEDGER_KEY_FILE)
        ledger._key_cache.clear()
        with self.assertRaises(ledger.LedgerKeyError):
            ledger.append('anything')


class AccountTests(AppTestCase):
    def setUp(self):
        super().setUp()
        for limiter in (auth._per_account, auth._per_address, auth._registrations):
            limiter._attempts.clear()

    def test_everything_needs_signing_in(self):
        client = self.client()
        for rule in self.app.url_map.iter_rules():
            if rule.endpoint.startswith(('static', 'auth.')) or rule.rule.startswith(('/login', '/register', '/health', '/forgot', '/reset')):
                continue
            url = re.sub(r'<int:[^>]+>', '1', rule.rule)
            url = re.sub(r'<[^>]+>', 'x', url)
            for method in rule.methods - {'HEAD', 'OPTIONS'}:
                response = client.open(url, method=method, json={} if method != 'GET' else None)
                if response.status_code == 302:
                    self.assertIn('/login', response.headers['Location'], url)
                else:
                    self.assertEqual(response.status_code, 401, f'{method} {url}')

    def test_only_administrators_change_roles(self):
        member, admin = self.person('member'), self.person('admin', admin=True)
        url = f'/api/admin/people/{member.id}'
        self.assertEqual(self.client(member).post(url, json={'is_admin': True}).status_code, 403)
        self.assertEqual(self.client(admin).post(url, json={'is_supervisor': True}).status_code, 200)
        self.assertTrue(User.objects(id=member.id).first().is_supervisor)
        self.assertEqual(self.client(admin).post(f'/api/admin/people/{admin.id}',
                                                 json={'is_active': False}).status_code, 409)
        self.client(admin).post(url, json={'is_active': False})
        self.assertIn(self.client(member).get('/api/reviewers').status_code, (401, 403))

    def test_administrator_role_written_into_the_database_does_not_work(self):
        member, admin = self.person('member'), self.person('admin', admin=True)
        self.assertTrue(ledger.verify_all()['valid'])
        member.update(set__role='org_admin')
        self.assertEqual(self.client(member).get('/admin').status_code, 302)
        self.assertEqual(self.client(member).post(f'/api/admin/people/{member.id}',
                                                  json={'is_admin': True}).status_code, 403)
        self.assertIn('role of Member was changed', str(ledger.verify_all()['errors']))
        # Copying the real administrator's entry does not help either.
        block = LedgerBlock.objects(event='person_changed', data__person=str(admin.id)).first()
        LedgerBlock(organization_id=block.organization_id, seq=99, event=block.event, timestamp=block.timestamp,
                    data={**block.data, 'person': str(member.id)}, previous_hash=block.previous_hash, hash=block.hash,
                    signature=block.signature, key_id=block.key_id).save()
        self.assertEqual(self.client(member).get('/admin').status_code, 302)
        self.assertEqual(self.client(admin).get('/admin').status_code, 200)

    def test_taking_the_role_away_works_at_once(self):
        first, second = self.person('first', admin=True), self.person('second', admin=True)
        self.client(first).post(f'/api/admin/people/{second.id}', json={'is_admin': False})
        self.assertEqual(self.client(second).get('/admin').status_code, 302)
        self.assertTrue(ledger.verify_all()['valid'])

    def test_create_admin_command(self):
        answers = 'boss@uni.edu\nboss\nThe Boss\na long password 1\na long password 1\n'
        result = self.app.test_cli_runner().invoke(args=['create-admin'], input=answers)
        self.assertEqual(result.exit_code, 0, result.output)
        client = self.client()
        client.post('/api/auth/login', json={'username': 'boss', 'password': 'a long password 1'})
        self.assertEqual(client.get('/admin').status_code, 200)

    def test_registration_ignores_roles_and_login_slows_guessing(self):
        data = {'full_name': 'New Person', 'username': 'newbie', 'email': 'New@uni.edu', 'password': 'long enough 1',
                'role': 'org_admin', 'is_supervisor': True}
        client = self.client()
        self.assertEqual(client.post('/api/auth/register', json=data).status_code, 201)
        user = User.objects(username='newbie').first()
        self.assertEqual((user.role, user.is_supervisor), ('member', False))
        self.assertEqual(client.post('/api/auth/login', json={'username': 'new@uni.edu', 'password': 'long enough 1'}
                                     ).status_code, 200)
        for number in range(8):
            response = client.post('/api/auth/login', json={'username': 'newbie', 'password': 'wrong'},
                                   headers={'X-Forwarded-For': f'1.2.3.{number}'})
            self.assertEqual(response.status_code, 401)
        self.assertEqual(client.post('/api/auth/login', json={'username': 'newbie', 'password': 'long enough 1'}
                                     ).status_code, 429)
        for bad in (None, [], {'username': {'$ne': ''}, 'password': {'$ne': ''}}):
            self.assertIn(client.post('/api/auth/login', json=bad).status_code, (400, 401))

    def test_forged_request_is_refused(self):
        self.app.config['WTF_CSRF_ENABLED'] = True
        client = self.client(self.person('someone'))
        self.assertIn(client.post('/api/reviewers/preview', json={}).status_code, (400, 403))
        page = client.get('/papers').get_data(as_text=True)
        token = re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)
        answer = client.post('/api/reviewers/preview', json={'name': 'Ana', 'expertise': 'methodology'},
                             headers={'X-CSRFToken': token})
        self.assertEqual(answer.status_code, 200, answer.get_data(as_text=True))

    def test_another_persons_paper_cannot_be_touched(self):
        paper_id = self.reviewed_paper(self.client(self.person('author')))
        run_id = AssessmentRun.objects.first().run_id
        other = self.client(self.person('other', supervisor=True))
        for url in ('submit', 'withdraw', 'runs', f'runs/{run_id}/stop', 'decision', 'versions'):
            answer = other.post(f'/api/papers/{paper_id}/{url}', json={})
            self.assertEqual(answer.status_code, 404, url)
        self.assertIn(other.delete(f'/api/papers/{paper_id}').status_code, (404, 405))

    def test_markup_in_a_paper_is_shown_as_text(self):
        body = BODY.replace('Counting leaves by hand', '<script>alert(1)</script> Counting leaves by hand')
        client = self.client(self.person('author'))
        paper_id = self.reviewed_paper(client, data=make_pdf(body.replace('A Small Study', '<img src=x onerror=a()>')))
        for tab in ('assessment', 'reviews', 'text', 'versions', 'record'):
            response = client.get(f'/paper/{paper_id}?tab={tab}')
            page = response.get_data(as_text=True)
            self.assertNotIn('<script>alert', page)
            self.assertNotIn('<img src=x', page)
            self.assertIn("default-src 'self'; style", response.headers['Content-Security-Policy'])

    def test_university_sign_in(self):
        self.app.config.update(OIDC_ENABLED=True, OIDC_ISSUER='https://sso.uni.edu', OIDC_ADMIN_EMAILS={'dean@uni.edu'},
                               OIDC_ALLOWED_EMAIL_DOMAINS={'uni.edu'}, OIDC_SUPERVISOR_EMAILS={'prof@uni.edu'})
        existing = self.person('member')

        def sign_in(**claims):
            provider = Mock()
            provider.authorize_access_token.return_value = {'userinfo': {
                'iss': 'https://sso.uni.edu', 'email_verified': True, 'name': 'A Name', **claims}}
            client = self.client()
            with patch('api.auth._get_oidc_client', return_value=provider):
                client.get('/api/auth/sso/callback')
            with client.session_transaction() as session:
                return session.get('user_id')

        self.assertTrue(User.objects(id=sign_in(sub='1', email='prof@uni.edu')).first().is_supervisor)
        dean = self.client(User.objects(id=sign_in(sub='9', email='dean@uni.edu')).first())
        self.assertEqual(dean.get('/admin').status_code, 200)
        self.assertIsNone(sign_in(sub='2', email='x@evil.com'))
        self.assertIsNone(sign_in(sub='3', email='y@uni.edu', email_verified=False))
        self.assertEqual(sign_in(sub='4', email='member@uni.edu'), str(existing.id))
        existing.reload()
        self.assertIsNone(existing.password_hash)
        existing.update(set__is_active=False)
        self.assertIsNone(sign_in(sub='4', email='member@uni.edu'))


if __name__ == '__main__':
    unittest.main()
