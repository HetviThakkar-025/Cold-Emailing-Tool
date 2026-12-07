# Progress

## Step 3: data loader and email pipeline (done)
- Copied the three CSVs to `data/`. Rewrote the loader: it validates rows, is idempotent, fills fields from enrichment and handles `GENERIC:` inboxes. Added `source_kind`.
- Built `backend/pipeline/` (MX lookup, polite crawler, candidate patterns, status rules, opt-in SMTP RCPT check, report). All tests are offline.
- Failed: nothing.

## Matching (done)
- `app/services/matching.py` and `GET /api/matches` (filters `sector`, `city`, `status`, `q`; 409 without a profile).
- Signals: `same_city`, `hometown`, `same_college` (IIT name normalisation, school entries skipped), `past_company`, `domain_fit` (scikit-learn TF-IDF), `sector_interest`, `role_fit`. Weights are documented as assumptions.
- Every reason carries evidence; a reason without evidence is dropped.
- Added the `hometown`/`activities` facts (schema, manual form, `api.ts`).
- Added `founders.enriched_fields` so each piece of evidence cites the page its field came from.
- Failed: nothing. The domain-fit thresholds were recalibrated after measuring cosines on the seed data (one-line descriptions give cosines around 0.06).

## Email engine (done)
- `app/services/email_gen.py`: the deterministic template engine (3 phrasings per slot, chosen by a hash of the founder id), `claims[]` and the faithfulness verifier.
- Endpoints `/api/emails/generate` (batch), `/check`, `/followup`. The test-send footer shows the intended recipient.
- Added `outreach.sent_at`, `follow_up_due` (+5 days on `contacted`), `followup_subject` and `followup_body`, with auto-migration.
- Failed and fixed:
  - the product-use check flagged "I used FastAPI"; it now only fires on the startup or its product;
  - domain-fit claims now cite each profile line separately.

## Mini eval (done)
- `backend/eval/profiles.json` (10 synthetic profiles) and `python -m eval.run_eval`, which writes `data/eval_report.md`.
- Result: 100/100 emails faithful, with no CGPA or phone, all distinct and all 90-130 words. The top-5 sector/city check passed for **9 of 10 profiles**.
- Failed: p05 (B2B SaaS + Delhi). Its top 5 are IIT Delhi alumni (`same_college`, 30 points) in other sectors; the first B2B SaaS founder is at rank 7. This is a real weighting trade-off, not a bug. It is left visible rather than tuned away.

## Part A: session isolation (done)
- Added `users_profile.session_id` and `outreach.session_id` (auto-migrated, indexed; rows created before sessions have null and are invisible to every session).
- `app/session.py`: the `X-Session-Id` header is required (8-64 letters, digits or dashes), otherwise 400. Profile, matches, emails and outreach are all scoped by it; founders and startups stay global.
- Rows from another session return 404 (not 403), so they never appear to exist.
- `DELETE /api/me` deletes this session's profile and outreach. `GET /api/health` already existed.
- New for the frontend: `GET /api/profile`, and `PUT /api/profile` (saves edited facts; facts without a snippet get the typed value as a `manual` snippet). Outreach rows now include `founder_name`, `startup_id` and `startup_name`.
- Tests: `tests/test_sessions.py` (8 tests) covers isolation between two sessions. Existing API tests now send a session header. Suite: 253 passed.
- Failed: nothing.

## Part B: frontend (done)
- React Router, TanStack Query and lucide-react. Added `react-router` and `@tanstack/react-query` to `frontend/package.json` only; no lockfile was written to the repo.
- Hand-written shadcn-style components in `src/components/ui`: alert, badge, button, card, checkbox, input, label, select (native), sheet (drawer with focus trap), skeleton, textarea, tooltip (hover and focus).
- Screens:
  - Profile (`/`): CV drop zone or manual form, then "Tell us more" (city, hometown, interest and activity chips); an editable "What we read" panel showing each fact's source on hover; Delete my data.
  - People (`/people`): ranked, sortable, filterable table with a sticky bulk "Generate emails" bar.
  - Founder drawer (`/people/:id`): reasons with evidence, ranked email candidates, unverified warning, Draft email.
  - Emails (`/emails`): editor with word count, faithfulness badge, Check, Facts used, prev/next, test send, mark contacted.
  - Tracker (`/tracker`): stats strip, six-column board with a status dropdown, notes, follow-up due badges and Draft follow-up.
- `src/lib/api.ts` is a typed client for every endpoint, with a shared `ApiError` and an `X-Session-Id` header from `src/lib/session.ts`.
- Verified in `~/proofr-fe-check`: `npx tsc --noEmit -p tsconfig.app.json` passes and `npm run build` passes (398 kB JS, 33 kB CSS).
- Smoke test: built SPA served by uvicorn against a temp DB; all routes return index.html; matches 409 → profile → matches → generate → contacted → DELETE /api/me all worked.
- Failed and fixed:
  - tsc error in `session.ts` (a `randomUUID` check narrowed the fallback to `never`); fixed on the second attempt.
  - Naive datetimes from SQLite were sent without a timezone; they are now serialised as UTC.
- Incident: the smoke test's test-send call used the SMTP settings in the repo's `.env` and delivered one `[TEST]` email to `MY_EMAIL` (the owner's own inbox; no founder was contacted). Later local runs blank `SMTP_HOST`.
- Not verified: the screens have not been checked in a real browser (no browser in WSL). They need a visual pass.

## Part C: deploy and docs (done, Docker build not run)
- `python -m pipeline.export` writes `data/email_results.json`.
- `app/bootstrap.py` seeds an empty database on startup from `data/*.csv` plus that file. A broken results file still loads the CSVs. It can be turned off with `SEED_ON_START=false`.
- Tests: `tests/test_export.py` (11 tests). `conftest.py` now blanks SMTP variables so tests can never use the real `.env`.
- Deploy files: a multi-stage `Dockerfile` (Node build, then Python/uvicorn on `$PORT`, non-root user, health check), `.dockerignore` (no `.env`, databases or PDFs) and `render.yaml` (free Docker web service, `/api/health`).
- Docs and config:
  - `README.md` rewritten as UTF-8;
  - `.env.example` completed (no values);
  - `.gitignore` now also covers `*.pdf` (except under `docs/`) and `data/email_report.md`; `.env`, `*.db`, `node_modules` and `dist` were already covered;
  - `docs/frontend.md` rewritten; `docs/pipeline.md` extended.
- Verified: 264 backend tests pass. The eval is unchanged (9/10 ranking, 100/100 emails). Frontend tsc and build pass.
- Failed and fixed: bootstrap rollback could not undo the CSV load (`load_all` commits), so a bad results file now degrades to CSV-only instead.
- Blocked: Docker is not available in WSL (see `docs/BLOCKERS.md`).

## Email and UI fixes (done)
- Proof sentence:
  - Projects and jobs now keep `details` (their CV bullets, or the third "what you did" column of the manual form).
  - `pick_proof` weighs specific terms (NLP, RAG, FastAPI) 3 and generic ones (Python, Machine Learning) 1, and also counts skill-area words in the description.
  - The sentence is written from the chosen fact's own line, with its leading verb in the past tense ("I built Fix My City, where I trained NLP models to summarise citizen reports and detect spam."). The old tech-list sentence remains the fallback.
- Wording:
  - Removed every time word ("currently", "a few days ago", "now") and every motivation claim from the templates.
  - The domain-fit hook no longer says "I've worked on X" (those terms can come from interests); it now says "My CV and X's work overlap on ...".
  - The verifier has a new `time` kind. It always flags "recently", "last month", "ago" and the like; it flags "currently" and "right now" unless the profile has a dated, ongoing education entry.
- Description: no longer pasted. One noun phrase of at most 12 words goes in one short sentence.
- Length: drafts stay 90–130 words. A one-skill line and a fact-free "happy to share my CV" offer keep sparse profiles above 90. Every slot still has three phrasings.
- Facts used:
  - The API returns `facts_used` on drafts and follow-ups: de-duplicated, with no plain name chips, and labelled ("Your skill", "Your project", "Founder role", "Startup sector", "Shared focus", ...).
  - Shared terms are display-cased (APIs, CI/CD, LLMs, NLP).
- Frontend:
  - Emails no longer scrolls horizontally. The layout's 1024px minimum width was removed; the draft and recipient panes stack below 1280px and sit side by side above it, with `min-w-0` on the grid children and break-all on long addresses; closed tooltips use `display: none` so they no longer widen the page.
  - Status copy is now: likely = "Pattern-based, not verified. Confirm before sending."; unknown = "Guess with no evidence. Confirm before sending."
  - People: the Role column is nowrap with a 13rem minimum. The Connection chip shows "Shares: NLP, LLMs" for domain fit and "Same city: Ahmedabad" etc. otherwise, and a smaller outlined chip for a second reason.
  - Profile: the "Add your city to unlock same-city matches" hint appears above the city field while it is empty. Facts panel and manual form accept "what you did" lines.
  - Tracker: the notes placeholder is "Add a note", with the helper text "Saved when you click away". Six 150px columns fit at 1280px; narrower windows show a "Scroll sideways to see every column" hint and the board scrolls on its own.
- Tests:
  - New `tests/test_email_proof.py` (36 tests): NLP is picked for a conversation-intelligence startup; paraphrase; specific over generic; time-word and motivation checks across templates and generated variants; verifier `time` flags; description phrase ≤12 words from the source for every seed startup; 90–130 words; three phrasings; chips.
  - Also two CV details tests and API assertions for `facts_used` and `time`. Two old tests were updated for the phrase-only description.
- Verified:
  - 302 backend tests pass.
  - Eval (eval profiles now have details): 9/10 ranking (p05 unchanged), and all 100 emails are faithful, within 90–108 words and distinct.
  - Frontend `tsc` and `npm run build` pass in `~/proofr-fe-check`.
- Failed: nothing outstanding. The new layouts have not been checked in a real browser at 1024 or 1280px; widths were reasoned from the CSS only.


## Final pass, Part 1: Dockerfile (done, image not built)
- The frontend stage now runs `rm -f package-lock.json && npm install --no-audit --no-fund`; there is no `npm ci` anywhere. The repo lockfile is not modified. README and BLOCKERS updated.
- Read-through of `Dockerfile` and `render.yaml`:
  - Start command: `uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}` from `/app/backend`.
  - Inside the image `ROOT_DIR` is `/app`, so the app serves `/app/frontend/dist` (copied from the Node stage) and seeds from `/app/data`.
  - With no `.env`, pydantic-settings ignores the missing file and all settings have defaults.
  - Render health check is `/api/health`, and the Docker HEALTHCHECK hits the same path on `$PORT`.
- Not verified: Docker is not available in WSL (Docker Desktop integration is off); not installed, per instructions.

## Final pass, Part 2: data and export (done)
- `python -m pipeline.export` was run from the existing `backend/app.db` only. It reads the database and writes JSON, with no network calls.
- Result: `data/email_results.json` is valid JSON (format 1) with 25 startups and 55 founders. Email status: 3 likely, 52 unknown.
- Personal data in the file:
  - founder names, all present in the CSVs;
  - 326 candidate addresses built from those names plus each startup's own domain;
  - 17 generic company inboxes;
  - one non-founder address seen on a company's public privacy-policy page, cited as evidence for the 3 likely Convin founders.
  - There are no profile or outreach rows and no phone numbers.
- Fixed: `likely` decisions now record the page the pattern came from as `email_evidence_url`. Previously it was only inside the candidate's evidence.
  - `pipeline/status.py` sets it for future runs. `pipeline/export.py` fills it from the stored candidates for existing rows, with no re-crawl.
  - 2 tests added.
- Empty-database start (TestClient, temporary `DATABASE_URL`, SMTP blank):
  - the app seeded 25 startups and 55 founders, applied the email results to 55 founders, and gave 3 likely and 52 unknown;
  - 25 startups have `mx_ok`; `/api/health` returns 200; `/api/matches` with no profile returns 409;
  - with `FRONTEND_DIST` pointing at a built dist, `/`, `/people/12` and `/tracker` serve index.html, and unknown `/api/*` returns 404.

## Final pass, Part 3: repo hygiene (done, read-only apart from small fixes)
- `git ls-files` tracks no `.env`, `*.db`, `node_modules`, `dist`, `.venv`, PDFs or `.claude/settings.local.json`; only `.env.example` matches. The one untracked, not-ignored file is `data/email_results.json`, which is meant to be committed. `.env`, `backend/app.db`, `backend/.venv`, `frontend/node_modules` and `data/email_report.md` are ignored.
- Secret scan (tracked and untracked files):
  - no passwords, API keys, tokens or private keys;
  - no copy of the owner's email address;
  - the only phone-shaped strings are placeholder numbers in tests (`98765 43210`, `90000 00000`).
  - The ignored `.env` holds real SMTP values. It is not tracked and is excluded from the Docker image by `.dockerignore`.
- Added `.claude/settings.local.json` to `.gitignore`. `.env.example` lists every setting in `app/config.py` plus `PORT`.
- README checks:
  - It is valid UTF-8 (no BOM, LF line endings).
  - Its commands exist: `requirements-dev.txt`, `seed.py`, `pipeline.run_emails`, `pipeline.export`, `eval.run_eval`, and the npm scripts `dev` and `build`.
  - Fixed: `python backend/eval/run_eval.py` from the repo root failed with `ModuleNotFoundError: app`. The script now adds `backend/` to `sys.path` when run as a file, and the README mentions that form.

## Final pass, Part 4: tests and checks (done)
- Backend: 304 passed, 0 failed (`python -m pytest -q` in `backend/`). New since last pass: evidence-URL tests for export and status, and a display-casing test ("SaaS", not "SAAS").
- Eval (`python backend/eval/run_eval.py`):
  - ranking 9/10 profiles; unsupported-claim check 100/100 emails; CGPA/phone 100/100; distinct 100/100; 90–130 words 100/100.
  - It exits 1 because p05 misses the ranking check: its top 5 are IIT Delhi alumni at Bengaluru AI/ML startups, and the first B2B SaaS founder is #7.
- Frontend (in `~/proofr-fe-check`): `tsc --noEmit -p tsconfig.app.json` exit 0; `npm run build` exit 0 (401 kB JS, 46 kB CSS).

## Final pass, Part 5: methodology numbers (done)
Computed from a database freshly seeded from `data/*.csv` with `data/email_results.json` applied; `backend/app.db` has the same 25/55 rows.
- 25 startups and 55 founders. Each sector has 5 startups. Founders per sector: AI/ML 10, B2B SaaS 12, Climate Tech 13, Developer Tools 11, Fintech 9.
- Education and past companies use `education` and `past_companies` from `founders.csv`, filled where empty by the same columns in `founders_enriched.csv` (8 founders enriched). Counts: education 12, past companies 21, both 6, neither 28.
- Startups in Gujarat: 4 (Ahmedabad 3, Surat 1). 6 startups have no city on record.
- Founder `source_kind`: primary 36, secondary 19.
- No row cites humantic.ai, LinkedIn, RocketReach, Crunchbase or ZoomInfo; `linkedin_url` is empty in every row. One enrichment row cites a founder-profile site: Rohit Taneja (Decentro), education and past companies, `https://foundertrace.com/founders/rohit-taneja/`. Left unchanged for the owner to decide.
- Maitreya Wagh (Bolna): education and past companies are both empty.
- Email status: likely 3, unknown 52, verified 0, catch-all 0.

## Export redaction (done)
- `pipeline/export.py` no longer writes any personal address found on a crawled page. `redact_evidence()` reduces each candidate's evidence to `{pattern, url, count}`, for example `{"pattern": "first.last", "url": "https://convin.ai/privacy-policy", "count": 1}`. It is idempotent on an already-redacted file.
  - Kept unchanged: the 326 guessed candidates and the generic inboxes. The database still holds the raw evidence; only the exported file is redacted.
- Re-ran `python -m pipeline.export` from the existing `backend/app.db` (no crawling, no network).
- Checked the file against the database:
  - none of the 8 personal addresses recorded in `email_sightings` and candidate evidence appears in it;
  - every one of the 341 addresses in it is a guessed candidate (325 distinct across 326 entries) or a generic inbox (16);
  - no evidence entry has an `address` key.
  - Status counts are unchanged (3 likely, 52 unknown), and the 3 likely founders keep `email_evidence_url` = `https://convin.ai/privacy-policy`.
- Tests: new `test_export_never_writes_personal_addresses_found_on_pages`. Export and status tests: 70 passed. Full backend suite: 305 passed.
- `docs/pipeline.md` updated.

## README for submission (done, screenshot not embedded)
- Added "Live demo" (https://proofr-wxn6.onrender.com: free-tier wake-up, SMTP intentionally unset so test-send says "SMTP not configured", per-session data that does not survive restarts, "Delete my data").
- Added "What Proofr will and won't do", checked against the code:
  - test-send always sends to `MY_EMAIL` (`routers/emails.py`);
  - `verified` is set only when an address is printed on the company's own page, and an SMTP accept gives at most `likely`;
  - the SMTP check is tested only against a local aiosmtpd server;
  - shipped data: 3 likely and 52 unknown.
- Rewrote Limitations to match the data: 25 startups and 55 founders; education for 12 of 55 and past companies for 21; 6 startups with no city; desktop-first UI; Docker and the 1024/1280px layouts checked manually by the author only.
  - Correction to the Part 5 note above: the Decentro (Rohit Taneja) row that cites a founder-profile aggregator is in `founders_enriched.csv` and is classed `secondary`. It fills nothing, because his `founders.csv` row (decentro.tech, primary) already has both fields.
- Test count in README: 305 passed (run now). Setup is per-OS, and each block now says it starts from the repo root. Added the PowerShell execution-policy hint for `Activate.ps1`.
- Not done: embedding `docs/test-send.png`. The file exists and is untracked but not ignored (no `.gitignore` change needed). However, it shows the owner's personal email address, full name, profile links and browser bookmarks, and its draft uses wording that has since been removed ("Recently I built…", "which is why Convin stood out to me").
- README is UTF-8, with no BOM and LF line endings. It contains no secrets, personal email addresses or phone numbers.

## Data corrections (done)
Cleared only filled cells; the rest of every row is unchanged.

Fields cleared per row (`founders.csv` and `founders_enriched.csv` both checked, because enrichment fills any field left empty in `founders.csv`):

| Row | Cleared | Count |
|---|---|---|
| `founders_enriched.csv` Sarvam AI / Vivek Raghavan | education, past_companies | 2 |
| `founders_enriched.csv` Sarvam AI / Pratyush Kumar | education, past_companies | 2 |
| `founders.csv` Sarvam AI founders | nothing (already empty) | 0 |
| `startups.csv` Sarvam AI | nothing (stage unchanged) | 0 |
| `startups.csv` Kombai | city | 1 |
| `startups.csv` Dubverse | city | 1 |
| Dubverse founders (both files) | nothing (already empty) | 0 |
| `founders.csv` Decentro / Rohit Taneja | education | 1 |
| `founders_enriched.csv` Decentro / Rohit Taneja | education | 1 |
| Rohit Taneja past_companies | kept | 0 |
| Convin founders (both files) | nothing (past_companies already empty) | 0 |

Total: 9 cells. Convin founders keep their education.

- The edited lines keep their original CSV quoting. The working-copy files were already CRLF, which is why plain `git diff` shows every line; `git diff --ignore-cr-at-eol` shows exactly the 6 edited lines.
- Loader on a temporary database:
  - 25 startups and 55 founders, `skipped=[]`, no warnings, no unmatched enrichment rows;
  - enriched 6 (was 8), nothing-to-fill 19, empty 29;
  - email results applied to 55 founders, with none unmatched or skipped.
- New counts:

  | Measure | Before | After |
  |---|---|---|
  | Founders with education | 12 | 9 |
  | Founders with past companies | 21 | 19 |
  | Both | 6 | 3 |
  | Neither | 28 | 30 |
  | Startups with no city | 6 | 8 |

  The 8 startups with no city: Dubverse, Everstage, Kombai, Rocketlane, Sprih, Sprinto, Tartan, ToolJet.
- Tests: `tests/test_seed.py::test_real_data_files_load_cleanly` pinned `enriched == 8`. It now expects 6 and also asserts each correction. Backend suite: 305 passed.
- Eval:
  - ranking is now 10/10 (was 9/10). p05-saas-delhi passes: with Sarvam no longer carrying IIT Delhi education, Scrut Automation (B2B SaaS) enters its top 5.
  - Emails: 100/100 faithful, no CGPA/phone, distinct, and 90–130 words. p01's word range moved from 91–108 to 92–108.
- Not changed (scope was data only): README still quotes the old numbers (9 of 10 ranking, education 12 of 55, past companies 21, 6 startups with no city). Its Decentro limitation also says that founder's row "already has education and past companies"; it now has past companies only.

## README numbers after the data corrections (done)
- README now says:
  - eval ranking 10/10 (all 100 emails pass);
  - education public for 9 of 55 founders and past companies for 19;
  - 8 of 25 startups with no city.
- The Decentro aggregator note now says the aggregator row fills nothing (its education was cleared, and `founders.csv` already supplies past companies), and that Rohit Taneja has no education on record.
- README is still UTF-8.
