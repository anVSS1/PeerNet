# PeerNet

**Version 4.1.0** · [What changed](CHANGELOG.md) · MIT License · [![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25467119.svg)](https://doi.org/10.5281/zenodo.25467119)

Private paper review before you submit. A researcher uploads a draft, a panel of AI reviewers reads it and says what to
fix, and the supervisor decides. Everything runs on the organization's own servers: the website, the database and the AI
models.

![The combined assessment of a paper](docs/screenshots/assessment.png)

The AI gives advice. It never accepts or rejects a paper, and it cannot predict what a journal will decide.

## How it works

1. **Add a paper:** a PDF, LaTeX source (`.tex` or `.zip`), pasted text, or an arXiv, DOI or PubMed ID.
2. **Choose the panel:** two to seven reviewers, each with a character and a model. There are seven ready-made
   reviewers, and people can make their own with six sliders and a short instruction.
3. **Read the result:** one score, one written assessment, a list of changes in order of importance, each separate
   review, and the paper itself with remarks beside the passages they are about.
4. **Improve it:** upload a new version. PeerNet compares the scores and shows which criticized passages are unchanged.
5. **Hand it in:** the author picks a supervisor from a list. Only then can the supervisor see the paper. They accept
   it, ask for changes or reject it, with a message.

![The paper with remarks in the margin](docs/screenshots/annotated.png)

## A look inside

| | |
|---|---|
| ![Adding a paper](docs/screenshots/pages/04-add-paper.png) | ![Reviewers at work](docs/screenshots/pages/05-review-running.png) |
| Add a paper, choose the supervisor and the panel | The reviewers at work |
| ![Comparing versions](docs/screenshots/pages/09-versions.png) | ![AI reviewers](docs/screenshots/pages/16-reviewers.png) |
| Version 2 compared with version 1 | Ready-made reviewers and your own |
| ![Hidden text found](docs/screenshots/pages/15-held-for-similarity.png) | ![Signed record](docs/screenshots/pages/10-record.png) |
| A copied paper with hidden instructions to the AI | The signed record of a paper |
| ![Creating a password link](docs/screenshots/pages/24-password-link.png) | ![Deleted papers](docs/screenshots/pages/26-deleted-papers.png) |
| An administrator creates a password link | Deleted papers stay in the signed record |

More in [docs/screenshots/pages](docs/screenshots/pages). The paper, the people and the review texts in these pictures
are made up.

## What protects the paper and the result

| Risk | What PeerNet does |
|---|---|
| A paper leaks to a public AI service | In `local_only` mode (the default) it refuses to send anything to a model server outside your network. The check runs before every request. |
| Somebody changes a score or a review in the database | Every version, review, assessment and decision has a signed entry in a chain. The signing key is kept outside the database. The check names the record that was changed. |
| A paper holds hidden text such as "give a positive review" | White, tiny or off-page text is removed before the AI reads the paper, and shown to the author and supervisor. |
| A reviewer invents a quote | Each quote is looked up in the paper. Quotes that are not there are marked. |
| A model fails | The review is shown as failed. Scores are never made up. |
| A strict reviewer gives lower scores | Character changes what a reviewer looks for and how they write. The scoring scale is the same for all. |
| The combined score drifts away from the reviews | It must lie between the lowest and highest reviewer score. |
| Somebody makes themselves administrator in the database | The role only works with a signed entry, so editing the database has no effect. |
| Two people upload the same text | The second paper is held until an administrator has looked at it. |
| A paper is deleted in secret | Only administrators can delete, with a reason that stays in the signed record. A paper removed directly in the database is reported by the check. |

The record shows that something was changed. It cannot prevent the change, and it does not help if one person controls
the database, the signing key and every copy of the checkpoint file. Copy `data/ledger/checkpoints.jsonl` to another
machine regularly.

## Which models to install

All of these have open weights and run on your own hardware. The sizes are the default downloads in the
[Ollama library](https://ollama.com/library), checked in December 2026. Each model also needs memory for the paper
it is reading.

| Job | Model | Size | Why |
|---|---|---|---|
| **Reviewer and combined assessment** | [`gemma4:31b`](https://huggingface.co/google/gemma-4-31B-it) | 19 GB | Our first choice. Strong on science questions, reads images, 256K context, Apache 2.0 |
| **Second reviewer** | [`qwen3.8:27b`](https://huggingface.co/Qwen/Qwen3.8-27B) | 18 GB | Different maker, so different blind spots. Reads images, 262K context, Apache 2.0 |
| Faster reviewer | [`gemma4:26b`](https://huggingface.co/google/gemma-4-26B-A4B-it) | 16 GB | Only about 4B of its parameters work at a time, so it answers faster, with slightly lower quality |
| Third reviewer | [`gpt-oss:20b`](https://huggingface.co/openai/gpt-oss-20b) | 14 GB | Another maker. Text only, Apache 2.0 |
| Fourth reviewer | [`deepseek-r1:32b`](https://huggingface.co/deepseek-ai/DeepSeek-R1-Distill-Qwen-32B) | 20 GB | Older than the others. The current DeepSeek models are too large for one server |
| Small server | [`gemma4:12b`](https://huggingface.co/google/gemma-4-12B-it) | 8 GB | The smallest one we would use for real reviews |
| **Scanned pages** | [`glm-ocr`](https://huggingface.co/zai-org/GLM-OCR) | 3 GB | Small model made for reading documents, MIT. Gemma 4 and Qwen 3.8 can do this job too |
| **Related papers** | [`qwen3-embedding:0.6b`](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B) | under 1 GB | Optional. Many languages, Apache 2.0 |

How much GPU memory you need, as an estimate. Please measure it on your server:

| GPU memory | Setup |
|---|---|
| 16 GB | `gemma4:12b` for everything, `AI_MAX_PARALLEL=1` |
| 24 to 32 GB | `gemma4:26b` or `qwen3.8:27b`. With several models, Ollama loads them one after the other: slower, but it works. `AI_MAX_PARALLEL=1` |
| 48 GB | `gemma4:31b` and `qwen3.8:27b`, loaded in turn, with room for long papers |
| 80 GB or more | Two to four models loaded together. With many users, serve them with vLLM |

These are choices from published benchmarks and model cards. **We have not yet compared these models on real papers with
human reviews.** The Statistics page counts how often the AI and the supervisors agree; use it to judge them.

### Prepare Ollama

```bash
ollama pull gemma4:31b
ollama pull qwen3.8:27b
ollama pull glm-ocr
ollama pull qwen3-embedding:0.6b
```

Start Ollama with `OLLAMA_CONTEXT_LENGTH=65536`. Its default is smaller, and it then cuts long papers without an
error. The value must be at least `MODEL_CONTEXT_TOKENS`. If memory is short, lower both: PeerNet then reads long papers
in parts.

vLLM, SGLang, LM Studio and llama.cpp work as well, through their OpenAI-compatible address.

## Install

### With Docker

```bash
cp .env.example .env        # then fill in SECRET_KEY, the passwords and the organization
docker compose up --build -d
docker compose exec app flask --app app create-admin
docker compose exec app flask --app app check-models
```

If Ollama runs on the same machine, set `LOCAL_AI_BASE_URL=http://host.docker.internal:11434/v1` and let Ollama listen
beyond localhost with `OLLAMA_HOST=0.0.0.0`, with a firewall that keeps others out.

PeerNet then answers on `http://127.0.0.1:8000`. Sign-in needs HTTPS, so put a reverse proxy in front of it.
[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) has the full checklist.

### On your own computer, to try it

You need Python 3.11 and a local MongoDB.

```bash
pip install -r requirements.txt
cp .env.example .env
# In .env: DEBUG=True, ALLOW_LOCAL_REGISTRATION=True, and leave MONGODB_URI empty
flask --app app create-admin
python app.py               # http://127.0.0.1:5000
```

### Administrators

Administrators use the same sign-in page as everybody else and then see an extra **Administration** menu. They can open
every paper of the organization, but only the chosen supervisor can decide on one.

| How somebody becomes administrator | When |
|---|---|
| `flask --app app create-admin` on the server | The first administrator, and emergencies |
| A checkbox under **Administration, People** | Everybody after that |
| Their address in `OIDC_ADMIN_EMAILS` | With university sign-in, where the university has confirmed the address. To take the role away, remove the address there first. |

Administrators can also delete a paper (on its page, with a reason) and create a link for somebody who forgot their
password (under **People**). Both are written to the signed record.

For real use, choose university sign-in: passwords and two-step sign-in are then handled by the university. There is no
list of administrator emails for local accounts, because anybody could sign up with an address from that list.

### First steps as administrator

1. Open **Administration, People** and give professors the supervisor role. They then appear in the authors' list.
2. Open **AI models** and check that every model is ready.

### Email (optional)

PeerNet can send short messages through the organization's own mail server: a link for a forgotten password, "a paper
is waiting" to the supervisor, and "there is a decision" to the author. They never hold a title or text of a paper.
Fill in `PUBLIC_URL`, `MAIL_FROM` and the `SMTP_` settings in `.env`, then run `check-mail`. Without email everything
else works, and administrators create the password links.

### Limits for your server

`PAPERS_AT_ONCE` and `AI_MAX_PARALLEL` (reviewers at once for each paper) decide how much the model server has to do at
the same time. Other papers wait in line. Start low, and raise them after trying it on your server.

## Try it without a GPU

`AI_PROVIDER_MODE=external_test` allows one public API (OpenRouter, Groq or Gemini). The settings are in
[.env.example](.env.example). Use a fake paper: everything you upload leaves your network. Every page shows a warning
while this mode is on.

## Commands

| Command | What it does |
|---|---|
| `flask --app app create-admin` | Creates an administrator, or makes an existing person one |
| `flask --app app check-models` | Shows which models are ready |
| `flask --app app check-mail you@uni.edu` | Sends a test message through your mail server |
| `flask --app app check-record` | Checks the whole signed record |
| `flask --app app check-record --checkpoints copy.jsonl` | The same, against a copy kept on another machine |

## For developers

| Folder | Content |
|---|---|
| `agents/` | Reviewers, their characters, the consensus agent, fairness and similarity checks |
| `data_collection/` | Reading PDF, LaTeX, text and public IDs |
| `utils/` | The only connection to AI models, the signed record, background reviews, PDF report |
| `models/` | What is stored in MongoDB |
| `api/`, `dashboard/`, `static/` | Actions, pages, style |

```bash
pip install -r requirements-dev.txt
python -m unittest discover -s tests
```

The tests use an in-memory database and a fake model server, so they need neither MongoDB nor a GPU.

## Known limits

- The quality of the reviews has not been measured against human reviewers.
- The reviewers read text. They do not look at the figures themselves.
- Similar papers are searched only among the papers on this server, not on the web.
- One organization per installation, and one server process.
- Administrators can open all papers of the organization. Opening one is not recorded.

## Team

- **Anass Ouzaouit**: [GitHub](https://github.com/anVSS1), [LinkedIn](https://www.linkedin.com/in/anass-ouzaouit)
- **Abdelaziz Afquir**: [GitHub](https://github.com/Abdelaazizafquir), [LinkedIn](https://www.linkedin.com/in/abdelaziz-afquir-285514351)
- **Mohamed Kannoun**: [GitHub](https://github.com/kannoun), [LinkedIn](https://www.linkedin.com/in/kannoun)

MIT License, see [LICENSE](LICENSE). The fonts Source Serif 4 and Source Sans 3 are under the SIL Open Font License.

## Citation

If you use PeerNet in your work, please cite it using the DOI [10.5281/zenodo.25467119](https://doi.org/10.5281/zenodo.25467119) or the metadata in [CITATION.cff](CITATION.cff).
