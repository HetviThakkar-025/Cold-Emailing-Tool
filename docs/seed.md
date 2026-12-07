# Seed

`backend/seed.py` is a thin command-line wrapper around `app/loader.py`'s `load_all()`, which loads `data/startups.csv`, `data/founders.csv` and the optional `data/founders_enriched.csv`. These are copies of the source batch files, left byte-for-byte unchanged.

Startups:
- Each startup is validated: it needs a name, a bare domain with no scheme or path, and an `http(s)` `source_url`.
- Empty cells become null, and an invalid `founded_year` is stored as null with a warning.

Founders:
- Founders are matched to startups by `startup_name`, case-insensitively and with whitespace trimmed.
- A `public_email` starting `GENERIC:` is a shared inbox. It is stored without the prefix in `startups.generic_email` and is never set as a founder's personal email.
- A personal `public_email` is only kept when it has an `http(s)` `public_email_source_url`. It counts as `verified` only when both the page and the address are on the startup's own domain.

Enrichment:
- Rows in `founders_enriched.csv` are matched on startup name and founder name. They fill `education` and `past_companies` only where the founder's field is empty, never overwriting.
- `enrichment_source_url` is recorded only when something was filled. Blank enrichment rows are counted, not treated as errors, but a row carrying data must have a source URL.

Idempotency: loading is idempotent. Rows are upserted by natural key, so ids stay stable. The CSV-derived fields are fully replaced, and enrichment is recomputed on every run. Founders and startups that disappeared from the CSVs are removed, unless outreach history references them.

`source_kind` (`primary` when the source URL's host is the startup's domain or one of its subdomains, otherwise `secondary`) is computed on the models and returned by the API.

Invalid rows are skipped with their file, line and reason, and the script prints a `LoadReport` with:
- loaded and skipped counts, with the reason for each skip
- source kinds
- generic inboxes
- enriched, nothing-to-fill and unmatched counts
- removals and warnings

Pass `--reset` to drop every table first (this also deletes your profile and your outreach history).
