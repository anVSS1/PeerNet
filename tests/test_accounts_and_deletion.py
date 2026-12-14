"""Passwords, email through a small real mail server, and deleting papers."""

import datetime
import email
import os
import re
import socketserver
import ssl
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(__file__))
from support import AppTestCase

import app as app_module
from api import auth
from config import Config
from data_collection.intake import file_path
from models.assessment_runs import AssessmentRun
from models.consensus import Consensus
from models.human_decisions import HumanDecision
from models.ledger_blocks import LedgerBlock
from models.paper_versions import PaperVersion
from models.papers import Paper
from models.reviews import Review
from models.users import User
from utils import jobs, ledger, mailer
from utils.deletion import delete_paper

OLD, NEW = 'a long password 1', 'another password 2'


class MailServer:
    """Speaks just enough SMTP for Python's mail client. Can offer STARTTLS."""

    def __init__(self, certificate=None):
        self.messages, self.logins = [], []
        mail = self

        class Handler(socketserver.StreamRequestHandler):
            def say(self, line):
                self.wfile.write(line.encode() + b'\r\n')

            def handle(self):
                self.encrypted = False
                self.say('220 test')
                while line := self.rfile.readline().decode().strip():
                    word = line.split()[0].upper()
                    if word == 'EHLO':
                        self.say('250-test')
                        self.say('250 AUTH PLAIN' if self.encrypted or not certificate else '250 STARTTLS')
                    elif word == 'STARTTLS':
                        self.say('220 go')
                        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                        context.load_cert_chain(certificate)
                        try:
                            self.connection = context.wrap_socket(self.connection, server_side=True)
                        except OSError:
                            return  # the client did not trust the certificate
                        self.rfile, self.wfile = self.connection.makefile('rb'), self.connection.makefile('wb', 0)
                        self.encrypted = True
                    elif word == 'AUTH':
                        mail.logins.append(self.encrypted)
                        self.say('235 ok')
                    elif word == 'DATA':
                        self.say('354 go')
                        lines = []
                        while (part := self.rfile.readline()) != b'.\r\n':
                            lines.append(part)
                        mail.messages.append(email.message_from_bytes(b''.join(lines), policy=email.policy.default))
                        self.say('250 ok')
                    elif word == 'QUIT':
                        return self.say('221 bye')
                    else:
                        self.say('250 ok')

        self.server = socketserver.ThreadingTCPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def make_certificate(path):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'localhost')])
    today = datetime.datetime.now(datetime.timezone.utc)
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                   .serial_number(1).not_valid_before(today - datetime.timedelta(days=1))
                   .not_valid_after(today + datetime.timedelta(days=1))
                   .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost')]), False)
                   .add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
                   .sign(key, hashes.SHA256()))
    with open(path, 'wb') as handle:
        handle.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))
        handle.write(certificate.public_bytes(serialization.Encoding.PEM))


class MailCase(AppTestCase):
    def setUp(self):
        super().setUp()
        for limiter in (auth._per_account, auth._per_address, auth._links_per_email, auth._links_per_address):
            limiter._attempts.clear()
        self.mail = MailServer()
        self.addCleanup(self.mail.close)

    def mail_on(self, **changes):
        self.configure(**{'SMTP_HOST': '127.0.0.1', 'SMTP_PORT': self.mail.port, 'SMTP_SECURITY': 'none',
                          'SMTP_USERNAME': '', 'SMTP_PASSWORD': '', 'MAIL_FROM': 'PeerNet <peernet@uni.edu>',
                          'PUBLIC_URL': 'https://peernet.uni.edu', **changes})

    def sign_in(self, name, password):
        return self.client().post('/api/auth/login', json={'username': name, 'password': password}).status_code

    def use(self, link, password=NEW):
        return self.client().post('/api/auth/reset', json={'token': link.split('#')[1], 'password': password})


class PasswordTests(MailCase):
    def test_reset_by_email(self):
        self.person('lina')
        self.mail_on()
        answer = self.client().post('/api/auth/forgot', json={'email': 'Lina@uni.edu'},
                                    headers={'Host': 'evil.example'})
        self.assertEqual(answer.status_code, 200)
        message = self.mail.messages[0]
        self.assertEqual(message['To'], 'lina@uni.edu')
        link = re.search(r'https?://\S+', message.get_content()).group()
        self.assertTrue(link.startswith('https://peernet.uni.edu/reset-password#'), link)
        self.assertNotIn(link.split('#')[1], str(User.objects.first().to_mongo()))

        self.assertEqual(self.use(link, 'short').status_code, 400)
        self.assertEqual(self.use(link).status_code, 200)
        self.assertEqual((self.sign_in('lina', OLD), self.sign_in('lina', NEW)), (401, 200))
        self.assertEqual(self.use(link, 'a third password 3').status_code, 400)
        self.assertEqual(self.mail.messages[1]['Subject'], 'Your password was changed')
        self.assertTrue(ledger.verify_all()['valid'])

    def test_unknown_address_gets_the_same_answer_and_no_mail(self):
        university = self.person('uni')
        university.update(set__password_hash=None, set__oidc_subject='1', set__oidc_issuer='x')
        self.person('gone').update(set__is_active=False)
        self.person('known')
        self.mail_on()
        answers = set()
        for name in ('nobody', 'uni', 'gone', 'known'):
            client = self.client()
            answer = client.post('/api/auth/forgot', json={'email': f'{name}@uni.edu'})
            answers.add((answer.status_code, answer.get_data(), client.get('/login').get_data(as_text=True)
                         .split('<div class="sheet">')[0].split('csrf-token')[1][70:]))
        self.assertEqual(len(answers), 1)
        self.assertEqual([message['To'] for message in self.mail.messages], ['known@uni.edu'])

    def test_asking_many_times_sends_few_mails(self):
        self.person('lina')
        self.mail_on()
        for _ in range(6):
            self.client().post('/api/auth/forgot', json={'email': 'lina@uni.edu'})
        self.assertEqual(len(self.mail.messages), 3)
        links = [re.search(r'https?://\S+', message.get_content()).group() for message in self.mail.messages]
        self.assertEqual(self.use(links[0]).status_code, 400)  # only the newest works
        self.assertEqual(self.use(links[2]).status_code, 200)

    def test_old_link(self):
        person, admin = self.person('lina'), self.person('admin', admin=True)
        link = self.client(admin).post(f'/api/admin/people/{person.id}/password-link').get_json()['link']
        User.objects(id=person.id).update(set__reset_expires=datetime.datetime(2020, 1, 1))
        self.assertEqual(self.use(link).status_code, 400)
        for data in ({}, {'token': ''}, {'token': None}, {'token': {'$ne': ''}}, []):
            body = {**data, 'password': NEW} if isinstance(data, dict) else data
            self.assertEqual(self.client().post('/api/auth/reset', json=body).status_code, 400)

    def test_link_from_an_administrator(self):
        person, admin, other = self.person('lina'), self.person('admin', admin=True), self.person('two', admin=True)
        url = f'/api/admin/people/{person.id}/password-link'
        self.assertEqual(self.client(person).post(url).status_code, 403)
        self.assertEqual(self.client(admin).post(f'/api/admin/people/{other.id}/password-link').status_code, 409)
        link = self.client(admin).post(url).get_json()['link']
        self.assertEqual(LedgerBlock.objects(event='password_link_created').first().actor_id, str(admin.id))
        self.assertEqual(self.use(link).status_code, 200)
        self.assertEqual(self.sign_in('lina', NEW), 200)
        self.assertEqual(self.client().post('/api/auth/forgot', json={'email': 'lina@uni.edu'}).status_code, 409)

    def test_changing_it_signs_out_other_devices(self):
        person = self.person('lina')
        here, elsewhere = self.client(person), self.client(person)
        self.assertEqual(here.post('/api/auth/password', json={'current': 'wrong', 'password': NEW}).status_code, 400)
        self.assertEqual(here.post('/api/auth/password', json={'current': OLD, 'password': 'short'}).status_code, 400)
        self.assertEqual(elsewhere.get('/papers').status_code, 200)
        self.assertEqual(here.post('/api/auth/password', json={'current': OLD, 'password': NEW}).status_code, 200)
        self.assertEqual(here.get('/papers').status_code, 200)
        self.assertEqual(elsewhere.get('/papers').status_code, 302)
        for _ in range(8):
            here.post('/api/auth/password', json={'current': 'wrong', 'password': OLD})
        self.assertEqual(here.post('/api/auth/password', json={'current': NEW, 'password': OLD}).status_code, 429)

    def test_pages(self):
        admin = self.person('admin', admin=True)
        self.person('lina')
        for url in ('/forgot-password', '/reset-password', '/login'):
            self.assertEqual(self.client().get(url).status_code, 200)
        for url in ('/account', '/admin', '/admin?tab=models', '/admin?tab=record'):
            self.assertEqual(self.client(admin).get(url).status_code, 200)


class EmailTests(MailCase):
    def test_alerts_hold_nothing_about_the_paper(self):
        author, prof = self.person('author'), self.person('prof', supervisor=True)
        self.mail_on()
        paper_id = self.reviewed_paper(self.client(author))
        self.assertEqual(self.mail.messages, [])
        self.client(author).post(f'/api/papers/{paper_id}/submit', json={'supervisor_id': str(prof.id)})
        self.client(prof).post(f'/api/papers/{paper_id}/decision',
                               json={'decision': 'rejected', 'feedback': 'The evaluation is not sound yet.'})
        self.assertEqual([m['To'] for m in self.mail.messages], ['prof@uni.edu', 'author@uni.edu'])
        for message in self.mail.messages:
            text = message['Subject'] + message.get_content()
            self.assertIn(f'https://peernet.uni.edu/paper/{paper_id}', text)
            for private in ('Leaf', 'Author', 'Prof', 'reject', 'evaluation'):
                self.assertNotIn(private, text)

    def test_broken_mail_server_does_not_stop_the_work(self):
        author, prof = self.person('author'), self.person('prof', supervisor=True)
        paper_id = self.reviewed_paper(self.client(author))
        self.mail_on(SMTP_PORT=1)
        answer = self.client(author).post(f'/api/papers/{paper_id}/submit', json={'supervisor_id': str(prof.id)})
        self.assertEqual(answer.status_code, 200)
        self.assertEqual(Paper.objects.first().status, 'submitted')

    def test_encryption_and_unknown_certificates(self):
        path = os.path.join(self.folder, 'cert.pem')
        make_certificate(path)
        server = MailServer(path)
        self.addCleanup(server.close)
        self.mail_on(SMTP_HOST='localhost', SMTP_PORT=server.port, SMTP_SECURITY='starttls',
                     SMTP_USERNAME='peernet', SMTP_PASSWORD='secret')
        with self.assertRaises(ssl.SSLError):
            mailer.deliver('a@uni.edu', 'x', 'y')
        self.assertEqual((server.messages, server.logins), ([], []))
        trusted = ssl.create_default_context(cafile=path)
        with patch('utils.mailer.ssl.create_default_context', return_value=trusted):
            mailer.deliver('a@uni.edu', 'x', 'y')
        self.assertEqual((len(server.messages), server.logins), (1, [True]))

    def test_settings_are_checked_at_the_start(self):
        for wrong in ({'PUBLIC_URL': ''}, {'MAIL_FROM': ''}, {'SMTP_SECURITY': 'maybe'}, {'PUBLIC_URL': 'peernet'},
                      {'SMTP_USERNAME': 'x'}):
            self.mail_on(**wrong)
            with self.assertRaises(RuntimeError, msg=wrong):
                app_module.create_app()
        self.mail_on()
        self.assertIsNone(mailer.settings_problem())

    def test_command(self):
        run = self.app.test_cli_runner().invoke
        self.assertNotEqual(run(args=['check-mail', 'a@uni.edu']).exit_code, 0)
        self.mail_on()
        self.assertEqual(run(args=['check-mail', 'a@uni.edu']).exit_code, 0)
        self.assertEqual(len(self.mail.messages), 1)


class DeletionTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.author, self.prof = self.person('author'), self.person('prof', supervisor=True)
        self.admin = self.person('admin', admin=True)
        self.paper_id = self.reviewed_paper(self.client(self.author))
        self.client(self.author).post(f'/api/papers/{self.paper_id}/submit', json={'supervisor_id': str(self.prof.id)})
        self.client(self.prof).post(f'/api/papers/{self.paper_id}/decision',
                                    json={'decision': 'rejected', 'feedback': 'The evaluation is not sound yet.'})
        self.url = f'/api/admin/papers/{self.paper_id}/delete'
        self.reason = {'reason': 'The author asked for it.'}

    def test_only_administrators_and_only_with_a_reason(self):
        for person in (self.author, self.prof):
            self.assertEqual(self.client(person).post(self.url, json=self.reason).status_code, 403)
            self.assertNotIn('Delete this paper', self.client(person).get(f'/paper/{self.paper_id}').text)
        self.assertEqual(self.client(self.admin).post(self.url, json={'reason': 'no'}).status_code, 400)
        self.assertIn('Delete this paper', self.client(self.admin).get(f'/paper/{self.paper_id}').text)
        self.assertEqual(Paper.objects.count(), 1)

    def test_everything_is_removed_and_the_record_stays_valid(self):
        copy = self.upload(self.client(self.person('copycat')), panel=None).get_json()['paper']['paper_id']
        self.assertEqual(Paper.objects(paper_id=copy).first().status, 'held')
        folder = file_path(self.paper_id, '')
        self.assertTrue(os.listdir(folder))
        self.assertEqual(self.client(self.admin).post(self.url, json=self.reason).status_code, 200)

        self.assertFalse(os.path.exists(folder))
        for model in (Paper, PaperVersion, Review, Consensus, HumanDecision, AssessmentRun):
            self.assertEqual(model.objects(paper_id=self.paper_id).count(), 0, model)
        self.assertEqual(Paper.objects(paper_id=copy).first().similar_papers, [])
        result = ledger.verify_all()
        self.assertTrue(result['valid'], result)
        page = self.client(self.admin).get('/admin?tab=record').text
        for text in ('The author asked for it.', 'Author', 'Admin'):
            self.assertIn(text, page)
        self.assertEqual(self.client(self.admin).post(self.url, json=self.reason).status_code, 404)

    def test_secret_deletion_is_still_noticed(self):
        for model in (Paper, PaperVersion, Review, Consensus, HumanDecision):
            model.objects(paper_id=self.paper_id).delete()
        self.assertIn('was deleted', str(ledger.verify_all()['errors']))
        # A made-up entry, and a real one changed to name this paper, do not excuse it.
        real = ledger.append('paper_deleted', 'another-paper', self.admin.id, {'reason': 'x'})
        LedgerBlock.objects(id=real.id).update(set__paper_id=self.paper_id)
        self.assertIn('the AI review it describes was deleted', str(ledger.verify_all()['errors']))

    def test_not_while_the_reviewers_work(self):
        Paper.objects.update(set__status='reviewing')
        self.assertEqual(self.client(self.admin).post(self.url, json=self.reason).status_code, 409)
        self.assertEqual(PaperVersion.objects.count(), 1)

    def test_interrupted_deletion_can_be_finished(self):
        with patch('utils.deletion.shutil.rmtree', side_effect=PermissionError('in use')):
            self.assertEqual(self.client(self.admin).post(self.url, json=self.reason).status_code, 500)
        self.assertIn('recorded as deleted but is still here', str(ledger.verify_all()['errors']))
        self.assertEqual(self.client(self.author).get(f'/paper/{self.paper_id}').status_code, 200)
        self.assertEqual(self.upload(self.client(self.author), url=f'/api/papers/{self.paper_id}/versions'
                                     ).status_code, 409)
        self.assertEqual(self.client(self.admin).post(self.url, json=self.reason).status_code, 200)
        self.assertEqual(LedgerBlock.objects(event='paper_deleted').count(), 1)
        self.assertTrue(ledger.verify_all()['valid'])

    def test_another_organization_is_out_of_reach(self):
        Paper.objects.update(set__organization_id='elsewhere')
        self.assertEqual(self.client(self.admin).post(self.url, json=self.reason).status_code, 404)


class LimitTests(AppTestCase):
    def test_papers_at_once_comes_from_the_settings(self):
        import subprocess
        code = "from utils import jobs; print(jobs._pools['reviewing']._max_workers, jobs._pools['reading']._max_workers)"
        for value, expected in (('1', '1 1'), ('5', '5 5'), ('0', '1 1')):
            result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True,
                                    env={**os.environ, 'PAPERS_AT_ONCE': value}, cwd=os.path.dirname(os.path.dirname(__file__)))
            self.assertEqual(result.stdout.strip(), expected, result.stderr)


if __name__ == '__main__':
    unittest.main()
