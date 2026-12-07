# Proofr

Proofr helps a student find startup founders worth writing to about an engineering internship, and drafts a short, honest first email to each one.

You upload a CV (or type your details). Proofr ranks a curated list of Indian startup founders by real, evidenced connections: same college, same city, a shared past employer, overlap between your projects and what the startup builds.

For each founder it then writes a deterministic draft in which every factual sentence links back to a line of your CV or to a stored, sourced field about the founder. A verifier re-reads the final text and flags anything it cannot trace.

## Live demo

**https://proofr-wxn6.onrender.com**

- It runs on Render's free tier, so the first load after a period of inactivity takes about a minute while the service wakes up.
- Test-send is intentionally not configured on the hosted app, so "Send test to myself" shows "SMTP not configured". This keeps the author's mailbox credentials off the server. Real test sends work when you run Proofr locally with SMTP set in `.env`.
- Profile and tracker data belong to your browser session (a random id kept in the browser). They are not durable on the free tier: the disk resets whenever the service restarts or is redeployed. "Delete my data" on the Profile page removes your session's data at any time.

## What Proofr will and won't do

- **No email is ever sent to a founder.** Proofr has no code path that sends mail to a founder's address. You send real emails yourself, from your own mail client.
- **Test-send goes only to `MY_EMAIL`.** "Send test to myself" delivers to the `MY_EMAIL` address set in `.env`, never to an address from the request or the founder record. A footer line names the founder the draft was meant for. Without `SMTP_HOST` and `MY_EMAIL`, it answers "SMTP not configured".
- **No API keys and no language models at runtime.** Matching uses scikit-learn TF-IDF. Drafts come from deterministic templates and are checked by a rule-based verifier. Everything uses free, local libraries.
- **Every email address has a status.** Each founder's address is labelled `verified` (printed on the company's own site), `likely` (a pattern inferred from addresses on the company's site, or accepted by an SMTP RCPT check, which never makes an address `verified`), `catch_all` (the domain accepts any address) or `unknown` (a guess with no evidence).
- **No address is mailbox-verified.** The SMTP RCPT check is built and tested against a local test server, but it was not run on real domains, because outbound port 25 is blocked on the author's network. In the shipped data no address is `verified` or `catch_all`: 3 are `likely` and 52 are `unknown`. Confirm any address before you use it.

## How it works

```
                    ┌────────────────────── browser ───────────────────────┐
                    │  React + TypeScript + Tailwind + React Router         │
                    │  Profile · People · Emails · Tracker                  │
                    │  sends X-Session-Id (random UUID in localStorage)     │
                    └───────────────────────────┬──────────────────────────┘
                                                │ /api/*
┌───────────────────────────────────────────────▼──────────────────────────────────────┐
│ FastAPI (backend/app)                                                                │
│                                                                                      │
│  routers/profile ──► services/cv_extract   PDF → facts, each with its source line    │
│  routers/matches ──► services/matching     evidence-backed signals, TF-IDF fit       │
│  routers/emails  ──► services/email_gen    template drafts + claims + verifier       │
│  routers/outreach, routers/me              tracker rows, delete my data              │
│                                                                                      │
│  SQLite (SQLAlchemy): startups, founders, email_sightings   ← global                 │
│                       users_profile, outreach               ← per session            │
│  also serves frontend/dist with an SPA fallback                                      │
└───────────────▲──────────────────────────────────────────────────────▲───────────────┘
                │ seed.py / first start                                │
     data/startups.csv, founders.csv,                    backend/pipeline (run by hand)
     founders_enriched.csv, email_results.json  ◄─export─ MX lookup · polite crawl of the
                                                          startup's own site · address
                                                          patterns · optional SMTP check
```

Useful docs:
- `docs/matching.md`, `docs/email_engine.md`, `docs/pipeline.md`, `docs/cv_extract.md`, `docs/seed.md` explain each module.
- `docs/frontend.md` describes the screens and the data flow.

## Setup

You need Python 3.12 and Node.js 20 or newer. Each block starts from the repo root. Run the backend and the frontend in two separate terminals.

### Windows (PowerShell)

```powershell
# backend
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1          # if scripts are blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements-dev.txt
python seed.py                      # loads data/*.csv into backend/app.db
uvicorn app.main:app --reload       # http://127.0.0.1:8000/api/health

# frontend, in a second PowerShell window, from the repo root
cd frontend
npm install
npm run dev                         # http://localhost:5173 (proxies /api to :8000)
```

### Linux / macOS

```bash
# backend
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
python seed.py
uvicorn app.main:app --reload

# frontend, in a second terminal, from the repo root
cd frontend
npm install
npm run dev
```

To serve everything from one port the way production does, run `npm run build` in `frontend/` and open http://127.0.0.1:8000. FastAPI serves `frontend/dist`.

## Environment variables

All variables are optional. Copy `.env.example` to `.env` in the repo root and fill in only what you need.

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite:///backend/app.db` | SQLite file |
| `FRONTEND_DIST` | `frontend/dist` | built frontend served by the API |
| `CORS_ORIGINS` | `http://localhost:5173` | dev origins allowed to call the API |
| `SEED_ON_START` | `true` | when the database has no startups, load `data/*.csv` and `data/email_results.json` on start |
| `PORT` | `8000` | port inside the Docker image |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USE_TLS`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | empty | mail server for test sends |
| `MY_EMAIL` | empty | the **only** address test sends go to |

Without SMTP settings the app works normally, and "Send test to myself" reports "SMTP not configured".

## Running the tests

```bash
cd backend
python -m pytest -q          # 305 passed
```

The tests are fully offline:
- they use temporary SQLite files, synthetic CVs built in code, and a local fake SMTP server;
- they never touch the network;
- they blank any SMTP settings from `.env`.

To check the frontend, run `npx tsc --noEmit -p tsconfig.app.json` and `npm run build` in `frontend/`. The build script runs the same type check first.

## Email pipeline and eval

Both commands run from `backend/`. Run the pipeline only when you mean to: it contacts real websites.

```bash
python -m pipeline.run_emails              # MX lookup + polite crawl + status rules → data/email_report.md
python -m pipeline.run_emails --smtp       # also RCPT-check candidates (needs outbound port 25)
python -m pipeline.export                  # data/email_results.json, used to seed deployments

python -m eval.run_eval                    # 10 synthetic profiles → table + data/eval_report.md
                                           # (or, from the repo root: python backend/eval/run_eval.py)
```

The crawler follows these rules:
- it reads only a fixed list of paths on each startup's own domain;
- it obeys robots.txt and waits 2 seconds between requests to a domain;
- it never visits LinkedIn or GitHub.

The SMTP check never sends a message.

The eval checks that:
- the top 5 matches include an expected sector or city;
- generated emails contain no unsupported claims and no CGPA or phone numbers;
- every email is distinct and 90–130 words long.

It reports real pass and fail counts. The current report shows all 10 profiles passing the ranking check, and all 100 generated emails passing the email checks.

## Deployment

The `Dockerfile` is multi-stage:
1. A Node stage builds the frontend. It deletes `package-lock.json` inside the image and runs `npm install` (not `npm ci`), so Linux resolves its own native binaries.
2. A Python stage runs uvicorn on `$PORT` and serves `frontend/dist`.

The image runs without a `.env`. `.env` files, databases and PDFs are excluded from the image.

```bash
docker build -t proofr .
docker run --rm -p 8000:8000 proofr       # http://localhost:8000
```

`render.yaml` deploys the same image as a free Render web service, with `/api/health` as the health check. On first start the app seeds itself from `data/`. The hosted demo leaves the SMTP variables unset on purpose. Add them in the Render dashboard only if you want test sends from a deployment.

## Limitations

- **Small, curated dataset.** There are 25 startups (5 in each of AI/ML, B2B SaaS, Climate Tech, Developer Tools and Fintech) and 55 founders. They were collected by hand, with a source URL for every row. Rankings only reorder this list; Proofr does not discover new founders.
- **Sparse public background data.** Education is public for only 9 of the 55 founders, and past companies for 19. A "same college" or "shared employer" match is strong when it appears, but its absence means little.
- **Missing cities.** 8 of the 25 startups have no city on record, so they can never produce a same-city match.
- **One aggregator source.** `data/founders_enriched.csv` has one row (Decentro, Rohit Taneja) whose source is a founder-profile aggregator. That source is classed as `secondary`. It fills nothing: its education was cleared, and the founder's own row in `founders.csv` (sourced from decentro.tech) already has past companies, so the aggregator's list is never used. Rohit Taneja has no education on record.
- **No mailbox verification.** Outbound port 25 was blocked on the author's network, so the SMTP check never ran on real domains. No address is `verified` or `catch_all`: 3 are `likely` (a pattern from the company's own site) and 52 are `unknown`. Treat every address as unconfirmed.
- **Free hosting resets the disk.** On Render's free plan the SQLite file is wiped on every restart or redeploy. Startups and founders come back from `data/`, but profiles, drafts and tracker history do not.
- **Sessions are not accounts.** A random id in the browser keeps each visitor's data apart on a shared deployment. It is not authentication.
- **Single-purpose demo.** The scoring weights are hand-picked assumptions, not measured. Drafts are deliberately plain templates, and real sending stays in your own mail client.
- **Desktop-first UI.** The screens are designed for windows 1024px wide and up; small phone screens are not a target.
- **Manually verified parts.** Only the author checked the Docker build and the layouts at 1024px and 1280px, by hand. The automated checks cover the backend tests, the eval, and the frontend type check and build.
