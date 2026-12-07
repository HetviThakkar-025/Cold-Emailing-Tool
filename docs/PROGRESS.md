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

