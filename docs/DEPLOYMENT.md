# Running PeerNet in an organization

One installation serves one organization. Give a second organization its own installation and database.

## Before the first real paper

1. **Secrets.** Copy `.env.example` to `.env`. Create `SECRET_KEY` and the database password. Make the file readable only
   for the person who runs the server.
2. **HTTPS.** The app listens on `127.0.0.1:8000`. Put a reverse proxy with a certificate in front of it. Set
   `TRUST_PROXY=True` only when exactly one proxy that you control sits in front.
3. **Database.** Keep MongoDB off the public network. The Compose file does not publish its port.
4. **Network.** Block outgoing traffic from the app server except to your model server, your sign-in service and your mail server. This
   backs up the check inside PeerNet. If people should add public papers by ID, also allow `export.arxiv.org`,
   `api.openalex.org` and `eutils.ncbi.nlm.nih.gov`; otherwise set `ONLINE_LOOKUP_ENABLED=False`.
5. **Models.** Keep `AI_PROVIDER_MODE=local_only`. Run `flask --app app check-models`. Check the context size of the
   model server (see the README).
6. **Sign-in.** Either use your university's OpenID Connect service: register
   `https://<your-address>/api/auth/sso/callback`, fill in the `OIDC_` settings, and list the exact email domains in
   `OIDC_ALLOWED_EMAIL_DOMAINS`. Or set `ALLOW_LOCAL_REGISTRATION=True` on a site only your members can reach.
7. **Administrator.** `docker compose exec app flask --app app create-admin`. Keep this account for emergencies.
8. **Email.** Optional. Fill in `PUBLIC_URL`, `MAIL_FROM` and the `SMTP_` settings, then run
   `docker compose exec app flask --app app check-mail you@your-university.edu`.
9. **Limits.** Set `PAPERS_AT_ONCE` and `AI_MAX_PARALLEL` for your GPU. Start with 1 and 1.
10. **Try-out.** Send a made-up paper all the way to a decision. Restore a backup once on another machine.

## The signed record

PeerNet creates a signing key in `data/ledger/` on first use.

- The record is only as safe as this key. Set `LEDGER_KEY_FILE` to a place the database administrator cannot read.
- Copy `checkpoints.jsonl` to another machine, for example every night. With that copy you notice even a fully rewritten
  record: `flask --app app check-record --checkpoints copy.jsonl`.
- If the key is lost, PeerNet stops adding entries. Restore it from the backup; it is never replaced silently.

## Backup

Two things belong together: the database and the `data` folder (papers, key, checkpoints).

- Windows: set `MONGODB_URI`, then run `scripts/backup_mongodb.ps1`. It saves both.
- Docker: `docker compose exec mongodb mongodump --archive --gzip -u <user> -p <password> > db.archive.gz`, and
  `docker compose cp app:/app/data ./data-backup`.

A deleted paper is still in older backups. Remove those backups when it has to be gone everywhere.

Encrypt the backups. They hold unpublished papers and the signing key.

## Limits of this setup

Reviews run inside the one app process. A restart stops running reviews; they are marked as failed and can be started
again. Do not raise the number of Gunicorn workers.

Version 4 does not read databases of version 3. Start with a new, empty database.

## Questions your organization must answer

- How long are papers and reviews kept, and when does an administrator delete them?
- Who may be an administrator? Administrators can open and delete every paper, and create password links for other
  people. These links and deletions are recorded, but a dishonest administrator could use a link to sign in as somebody
  else. University sign-in avoids this.
- Who looks at papers that are held because of similar text?
- Do authors know that the review is written by AI?
