# Email pipeline

`backend/pipeline/` is an offline command-line tool (`python -m pipeline.run_emails [--smtp] [--domain d]`) that finds founder email addresses using only public, first-party evidence. Running it writes `data/email_report.md`.

Modules:
- `mx.py`: `lookup_mx()` resolves MX records with dnspython. `classify_provider()` maps the MX hosts to google, microsoft, zoho or other. The results go into `mx_ok` and `mx_provider`.
- `crawl.py`: `Crawler.crawl()` fetches at most nine fixed paths on `https://<domain>`.
  - It obeys robots.txt, per host. If robots.txt can't be read (a 5xx or 401/403 response, or a network error), it blocks everything; a 404 allows everything.
  - It sends a clear User-Agent and makes at most one request per 2 seconds per domain (`RateLimiter`), with a 10 s timeout.
  - It follows redirects only within the same domain, never follows page links, runs no JavaScript, and refuses LinkedIn and GitHub hosts.
  - `extract_addresses()` reads `mailto:` links and visible text (skipping scripts) and keeps only addresses on the company's own domain. `classify_address()` labels each one generic (info, hello, careers…) or personal.
  - Every sighting is stored with its page URL in `email_sightings`.
- `candidates.py`: `candidates_for()` builds first@, first.last@, firstl@, f.last@, first_last@ and last@ from an ASCII-folded name with honorifics dropped. A surname that is only an initial gives only the first-name forms. `PATTERN_PRIORS` holds the ordering weights, which are explicitly assumptions, not measured. `infer_pattern()` matches a personal local part against known founder names, or accepts only unambiguous shapes such as `x.yyy` or `xxx_yyy`.
- `status.py`: `decide()` applies the status rules.
  - `verified`: the exact address is printed on the company's own site; confidence 0.95, with the evidence URL.
  - `likely`: MX ok and a pattern inferred from a personal address on the domain. Confidence is 0.6 to 0.8, scaled down when inferred patterns conflict.
  - `unknown`: ranked guesses with low confidence (prior × 0.5), the top one flagged `is_guess`, and the founder email left null. When there is no MX, confidence is 0 and there are no candidates.
  - `catch_all`: never set offline.
- `smtp_check.py`: off by default. Each domain gets one connection with `MAIL FROM:<>`, a random catch-all probe, then RCPT TO for up to three candidates per founder. RCPTs are rate-limited, and the connection ends with RSET and QUIT. DATA, `sendmail` and `send_message` are disabled in code. The first unreachable connection aborts the whole phase and logs "port 25 blocked". A catch-all domain sets `catch_all`. On a server that is not catch-all, an accepted RCPT upgrades the founder to `likely` at 0.85, and a founder whose every candidate is rejected is set to `unknown`.
- `run_emails.run_pipeline()`: orchestrates the run and commits after each domain. It never downgrades an address that seeding verified from a company page, and fills `startups.generic_email` from the crawl only when it is empty.
- `report.py`: renders the counts.

`pipeline/export.py` (`python -m pipeline.export`) writes the results to `data/email_results.json`:
- per startup, keyed by domain: `mx_ok`, `mx_provider`, `generic_email`;
- per founder, keyed by `domain|name`: address, status, confidence, method, evidence URL and candidates.
- personal addresses seen on crawled pages are never written. Each candidate's evidence is reduced to `{pattern, url, count}` (for example `first.last`, the page, and how many addresses on it matched). Guessed candidate addresses and generic inboxes are kept. The database itself is unchanged.

`app/bootstrap.py` uses `apply_results` to restore them when a fresh deployment seeds an empty database, so the crawler never has to run on the host.
