# Changes

## 4.0.0 (December 2026)

PeerNet is now a private workspace that runs completely on an organization's own servers. Most of it was rewritten.

**New**
- Local AI models for everything, through Ollama, vLLM or any OpenAI-compatible server. Papers cannot be sent outside
  the network.
- Authors choose a model for each reviewer, and their supervisor from a list. The supervisor accepts, asks for changes
  or rejects.
- The paper with remarks beside the passages they are about.
- New versions, with a comparison of scores and of the criticized passages.
- LaTeX files and projects, and scanned PDFs through a local vision model.
- Text hidden in a paper to influence the AI is removed and reported.
- University sign-in (OpenID Connect).
- A new design that also works on phones, and a new PDF report.

**Better**
- Reviewers read the whole paper. Their quotes are checked against it, and a failed review never gets a made-up score.
- A reviewer's character no longer changes the scoring scale.
- The record is signed with a key kept outside the database. It detects changed, added and deleted records.
- Administrator roles need a signed entry.

**Removed**
- Gemini, Groq and OpenRouter as built-in services. One public API can be used in a test mode, for fake papers.
- Batch upload, JSON upload, Semantic Scholar import, and the search and analytics APIs.

Databases of version 3 cannot be used. Start with a new one.

## Earlier versions

See the [releases](https://github.com/anVSS1/PeerNet/releases) for 3.0.0, 2.0.0 and 1.0.0.
