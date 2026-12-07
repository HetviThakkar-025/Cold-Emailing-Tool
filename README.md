# Proofr

Proofr helps a student find startup founders worth writing to about an engineering internship, and drafts a short, honest first email to each one.

You upload a CV (or type your details). Proofr ranks a curated list of Indian startup founders by real, evidenced connections: same college, same city, a shared past employer, overlap between your projects and what the startup builds.

For each founder it then writes a deterministic draft in which every factual sentence links back to a line of your CV or to a stored, sourced field about the founder. A verifier re-reads the final text and flags anything it cannot trace.

Proofr never emails founders. The only email it can send is a test copy to your own address.

No paid APIs, no API keys, no language models: everything runs locally with free libraries.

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

You need Python 3.12 and Node.js 20 or newer. Run every command from the repo root unless a step says otherwise.

### Windows (PowerShell)

```powershell
# backend
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python seed.py                      # loads data/*.csv into backend/app.db
uvicorn app.main:app --reload       # http://127.0.0.1:8000/api/health

# frontend, in a second PowerShell window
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

# frontend, in a second terminal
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
python -m pytest -q
```

The tests are fully offline:
- they use temporary SQLite files, synthetic CVs built in code, and a local fake SMTP server;
- they never touch the network;
- they blank any SMTP settings from `.env`.

To check the frontend types, run `npx tsc --noEmit -p tsconfig.app.json` in `frontend/`.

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

It reports real pass and fail counts. The current report shows 9 of 10 profiles passing the ranking check, and why the tenth does not.

## Deployment

The `Dockerfile` is multi-stage:
1. A Node stage builds the frontend. It deletes `package-lock.json` inside the image and runs `npm install` (not `npm ci`), so Linux resolves its own native binaries.
2. A Python stage runs uvicorn on `$PORT` and serves `frontend/dist`.

The image runs without a `.env`. `.env` files, databases and PDFs are excluded from the image.

```bash
docker build -t proofr .
docker run --rm -p 8000:8000 proofr       # http://localhost:8000
```

`render.yaml` deploys the same image as a free Render web service, with `/api/health` as the health check. On first start the app seeds itself from `data/`. Add the SMTP variables in the Render dashboard only if you want test sends.

## Limitations

- **Port 25 is usually blocked.** Most home ISPs and cloud hosts block outbound port 25, so the optional SMTP RCPT check often can't run. Most addresses then stay `likely` or `unknown`, and only addresses printed on a company's own page are `verified`. Treat every unverified address as a guess.
- **Small, curated dataset.** There are 25 startups and 55 founders, collected by hand with a source URL for each row. Rankings only reorder this list; Proofr does not discover new founders.
- **Education data is sparse.** Few founders have education or past employers on record. A "same college" match is strong when it appears, but its absence means little.
- **Free hosting resets the disk.** On Render's free plan (and similar hosts) the SQLite file is wiped on every deploy or restart. Startups and founders come back from `data/`, but profiles, drafts and tracker history do not, so tracker data is not durable there.
- **Sessions are not accounts.** A random id in the browser keeps reviewers' data apart on a shared deployment. It is not authentication.
- **Single-purpose demo.** The scoring weights are hand-picked assumptions, not measured. Drafts are deliberately plain templates. Real sending stays in your own mail client.
