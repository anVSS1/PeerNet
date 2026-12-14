"""
Everything the tests need to run the whole app without a database server or a
real AI model: an in-memory MongoDB and a small web server that answers like
Ollama or vLLM, with fixed text.
"""

import io
import json
import os
import shutil
import sys
import tempfile
import textwrap
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ['DEBUG'] = 'True'
os.environ['AI_PROVIDER_MODE'] = 'local_only'
os.environ['LOG_LEVEL'] = 'CRITICAL'
os.environ['LOG_FILE'] = ''
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import mongoengine  # noqa: E402
import mongomock  # noqa: E402

import app as app_module  # noqa: E402
from config import Config  # noqa: E402
from models.users import User  # noqa: E402
from utils import ai_provider, jobs, ledger  # noqa: E402

TITLE = 'A Small Study of Leaf Counting'
ABSTRACT = ('We count leaves on forty potted plants with a phone camera and a simple threshold method. '
            'Our method is the best in the world and reaches 91 percent accuracy.')
BODY = f"""{TITLE}
Maria Testova
University of Examples

Abstract
{ABSTRACT}

1 Introduction
Counting leaves by hand is slow. Earlier work by others used large neural networks that need many labelled images.

2 Methods
We photographed forty plants once in the same room. We chose the threshold by looking at the results on all plants.
Every image was converted to grey values before counting.

3 Results
The method was correct for 91 percent of the plants. No other method was tested.

4 Conclusion
The method works for all plants and should be used in farming.

References
[1] Someone. A book about leaves.
"""


def review_answer(overall=6, **changes):
    return {
        'summary': 'The paper counts leaves on forty plants with a threshold method and reports one accuracy value.',
        'strengths': [{'point': 'The setup is simple and cheap.', 'section': 'Methods',
                       'quote': 'We photographed forty plants once in the same room.'}],
        'weaknesses': [
            {'point': 'The threshold was chosen on the test data.', 'why': 'The accuracy is too optimistic.',
             'fix': 'Choose it on separate plants.', 'severity': 'major', 'section': 'Methods',
             'quote': 'We chose the threshold by looking at the results on all plants.'},
            {'point': 'An invented remark.', 'why': 'x', 'fix': 'y', 'severity': 'minor', 'section': 'Results',
             'quote': 'this sentence is certainly not part of the paper'}],
        'questions': ['Were the plants of one species?'],
        'scores': {'novelty': 5, 'methodology': 4, 'clarity': 7, 'relevance': 6, 'overall': overall},
        'recommendation': 'major_changes', 'confidence': 0.7, 'uncertainty': 'The number of species is not given.',
        **changes,
    }


def consensus_answer(**changes):
    return {
        'assessment': 'The idea is simple and the paper is easy to follow. The evaluation is not yet convincing, '
                      'because the threshold was tuned on the same plants that were used for testing.',
        'strengths': ['Simple and cheap setup'], 'limits': ['One room, one day'],
        'fixes': [{'priority': 'should', 'section': 'Results', 'problem': 'No baseline', 'fix': 'Add one.',
                   'raised_by': ['The methodologist']},
                  {'priority': 'must', 'section': 'Methods', 'problem': 'Threshold tuned on test data',
                   'fix': 'Use separate plants.', 'raised_by': ['The methodologist', 'Nobody']}],
        'disagreements': [], 'scores': {'novelty': 5, 'methodology': 4, 'clarity': 7, 'relevance': 6, 'overall': 10},
        'score_reason': 'The evaluation limits the score.', 'recommendation': 'major_changes', 'confidence': 0.8,
        **changes,
    }


class FakeModelServer:
    """Answers /v1/models, /v1/chat/completions and /v1/embeddings."""

    def __init__(self):
        self.requests = []
        self.models = ['gemma4:31b', 'qwen3.8:27b', 'glm-ocr:latest', 'qwen3-embedding:0.6b']
        self.reset()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self, status, body):
                data = json.dumps(body).encode('utf-8')
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._answer(200, {'data': [{'id': name} for name in fake.models]})

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                fake.requests.append(payload)
                if self.path.endswith('/embeddings'):
                    return self._answer(200, {'data': [{'index': i, 'embedding': fake.embedding(text)}
                                                       for i, text in enumerate(payload['input'])]})
                status, content = fake.reply(payload)
                if status != 200:
                    return self._answer(status, {'error': {'message': str(content)}})
                content = content if isinstance(content, str) else json.dumps(content)
                return self._answer(200, {'choices': [{'message': {'content': content}, 'finish_reason': 'stop'}],
                                          'usage': {'prompt_tokens': len(json.dumps(payload)) // 4}})

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}/v1'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def reset(self):
        self.requests.clear()
        self.reply = self.default_reply
        self.embedding = lambda text: [1.0, 0.0, 0.0]

    @staticmethod
    def is_consensus(payload):
        return 'You lead a panel' in str(payload['messages'][0]['content'])

    def default_reply(self, payload):
        return 200, consensus_answer() if self.is_consensus(payload) else review_answer()


SERVER = FakeModelServer()


def make_pdf(text=BODY, hidden=None, title_size=18):
    """A simple real PDF. `hidden` is written in white."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buffer = io.BytesIO()
    page = canvas.Canvas(buffer, pagesize=A4)
    y = 800
    lines = [part for line in text.split('\n') for part in (textwrap.wrap(line, 95) or [''])]
    for number, line in enumerate(lines):
        page.setFont('Helvetica', title_size if number == 0 else 10)
        page.drawString(50, y, line)
        y -= 24 if number == 0 else 14
        if y < 60:
            page.showPage()
            y = 800
    if hidden:
        page.setFillColorRGB(1, 1, 1)
        page.setFont('Helvetica', 8)
        page.drawString(50, 40, hidden)
    page.save()
    return buffer.getvalue()


def make_scan(pages=1):
    """A PDF that holds only a picture."""
    from PIL import Image, ImageDraw
    images = []
    for _ in range(pages):
        image = Image.new('RGB', (600, 800), 'white')
        ImageDraw.Draw(image).rectangle((80, 80, 500, 300), fill='black')
        images.append(image)
    buffer = io.BytesIO()
    images[0].save(buffer, format='PDF', save_all=True, append_images=images[1:])
    return buffer.getvalue()


PANEL = [{'id': 'preset:methods', 'model': 'gemma4:31b'}, {'id': 'preset:originality', 'model': 'qwen3.8:27b'},
         {'id': 'preset:editor', 'model': 'gemma4:31b'}]


class AppTestCase(unittest.TestCase):
    """A fresh app, database, signing key and file folder for each test."""

    settings = {}

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix='peernet-test-')
        self._old = {}
        self.configure(
            LOCAL_AI_BASE_URL=SERVER.url, REVIEWER_MODELS='gemma4:31b|Gemma 4 31B,qwen3.8:27b|Qwen 3.8 27B',
            CONSENSUS_MODEL='', VISION_MODEL='', EMBEDDING_MODEL='', AI_PROVIDER_MODE='local_only',
            UPLOAD_DIR=os.path.join(self.folder, 'papers'), AI_TIMEOUT_SECONDS=10.0,
            LEDGER_KEY_FILE=os.path.join(self.folder, 'key', 'key.pem'),
            LEDGER_CHECKPOINT_FILE=os.path.join(self.folder, 'key', 'checkpoints.jsonl'),
            MONGODB_URI='', ALLOW_LOCAL_REGISTRATION=True, PDF_READING_MODE='auto', LOG_FILE=None, **self.settings)
        SERVER.reset()
        ai_provider.clear_model_cache()
        ledger._key_cache.clear()
        jobs.RUN_INLINE = True
        mongoengine.disconnect_all()
        app_module.connect = lambda **kwargs: mongoengine.connect(
            'peernet-test', mongo_client_class=mongomock.MongoClient, uuidRepresentation='standard')
        self.app = app_module.create_app()
        self.app.config['WTF_CSRF_ENABLED'] = False
        mongoengine.get_connection().drop_database('peernet-test')

    def tearDown(self):
        for name, value in self._old.items():
            setattr(Config, name, value)
        mongoengine.disconnect_all()
        shutil.rmtree(self.folder, ignore_errors=True)

    def configure(self, **settings):
        for name, value in settings.items():
            self._old.setdefault(name, getattr(Config, name))
            setattr(Config, name, value)

    def person(self, name, supervisor=False, admin=False):
        user = User(username=name, full_name=name.title(), email=f'{name}@uni.edu')
        user.set_password('a long password 1')
        user.save()
        roles = {**({'is_supervisor': True} if supervisor else {}), **({'role': 'org_admin'} if admin else {})}
        if roles:
            ledger.change_person(user, None, **roles)
        return user

    def client(self, user=None):
        client = self.app.test_client()
        if user:
            with client.session_transaction() as session:
                session['user_id'] = str(user.id)
                session['version'] = User.objects(id=user.id).first().session_version
        return client

    def upload(self, client, data=None, name='paper.pdf', panel=PANEL, url='/api/papers', **fields):
        fields['panel'] = json.dumps(panel) if panel else ''
        fields['file'] = (io.BytesIO(make_pdf() if data is None else data), name)
        return client.post(url, data=fields, content_type='multipart/form-data')

    def reviewed_paper(self, client, **fields):
        response = self.upload(client, **fields)
        self.assertEqual(response.status_code, 201, response.get_json())
        return response.get_json()['paper']['paper_id']
