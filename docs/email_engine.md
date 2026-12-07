# Email engine

`backend/app/services/email_gen.py` writes cold-email drafts with a deterministic template engine; no language model is involved. The point is that every statement in a draft can be traced to a stored fact, so the user never sends something untrue.

`EmailBuilder` assembles the draft in a fixed order:
1. a greeting with the founder's first name
2. an intro with the user's name, degree, field and institution (`pick_education` skips school entries and never prints a year)
3. a hook built from the strongest match reason
4. one proof sentence naming the project or job with the best tech overlap with the startup (`pick_proof`)
5. a single 15-minute ask
6. a sign-off with the name and the GitHub/LinkedIn links

Optional sentences (the stored startup description, the second reason, a skills line, a closing) are added only until the body reaches 90 words, and never past 130.

Variation: every slot has three phrasings, chosen by `_variant`, a SHA-256 hash of the founder id and slot name. The same founder always gets the same draft, and different founders get different ones.

Claims: each factual sentence produces `Claim`s `{sentence, fact_type, fact_ref, source, source_url}`. The source is the profile snippet, or the stored `founder.*`/`startup.*` field plus its URL.

Verifier: `verify()`, also exposed as `check()`, re-reads the final text. It does not trust the generator. It flags:
- numbers, skills (from the skills taxonomy), cities, URLs and capitalised names (companies, institutions, projects) that are not found in an allowed set. The allowed set (`allowed_facts`) is built only from profile fact values, never raw CV text, plus the founder and startup fields.
- CGPA/GPA mentions, phone numbers, claims to have used the startup's product, and flattery clichés

It returns `faithful` and `unsupported[]`.

Endpoints:
- `POST /api/emails/generate` drafts for several founders and saves or replaces `drafted` outreach rows.
- `POST /api/emails/check` warns about edited text but never blocks it.
- `POST /api/emails/followup` uses `generate_followup` to draft a short nudge from the same facts.
- Setting an outreach row to `contacted` stamps `sent_at` and `follow_up_due` (5 days later).
- Test-send still delivers only to `MY_EMAIL`, adding the footer line "Intended recipient: <address> (<status>, confidence)".
