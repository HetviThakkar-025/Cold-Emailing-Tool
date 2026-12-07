# Email engine

`backend/app/services/email_gen.py` writes cold-email drafts with a deterministic template engine; no language model is involved. The point is that every statement in a draft can be traced to a stored fact, so the user never sends something untrue.

`EmailBuilder` assembles the draft in a fixed order:
1. a greeting with the founder's first name
2. an intro with the user's name, degree, field and institution (`pick_education` skips school entries and never prints a year)
3. a hook built from the strongest match reason. It is stated as a plain shared fact ("Bolna and I are both in Bengaluru", "My CV and Dubverse's work overlap on dubbing and languages"), never as a motivation ("which is why X stood out to me").
4. one proof sentence about the project or job that overlaps most with the startup (see below)
5. a single 15-minute ask
6. a sign-off with the name and the GitHub/LinkedIn links

Optional sentences are added in this order, only until the body reaches 90 words and never past 130:
- the short description sentence
- the second reason
- a second action from the same project or job
- a skills line
- a closing
- a fact-free "happy to share my CV" offer, so that sparse profiles still reach 90 words

**Proof sentence.** `pick_proof()` scores every project and job by how its terms overlap the startup's description and sector. The terms are its name, its tech and its "what you did" lines (`details`, the exact CV bullets or the third column of the manual form).
- A term overlaps when the startup's text names it, or names a word from its skill area (for example "conversation" counts for NLP).
- Specific terms (NLP, RAG, FastAPI, Kubernetes) weigh 3. Generic ones (Python, Java, Machine Learning, AI, data analysis) weigh 1. So a conversation-intelligence startup gets the NLP project, not the Python/ML one.
- Ties go to the fact sharing more description words, then to projects, then to the earlier fact.

The sentence is then written from that fact's own source line. `action_clause()` lightly paraphrases a CV bullet: it puts the leading verb into the past tense ("Trained", "Build", "Designing" become "trained", "built", "designed") and keeps the rest verbatim.

It gives up on a line that:
- does not start with a verb
- is too short
- can't be shortened cleanly
- contains a time word

Example: "I built Fix My City, where I trained NLP models to summarise citizen reports and detect spam." The claim's source is the exact line. Without a usable line, the old tech-list sentence is the fallback.

**Description.** The stored description is never pasted. `description_phrase()` takes one noun phrase of at most 12 words from it. It cuts at clause markers such as "that", "which", "using" and "including" and keeps the startup's own verb. The result is used in one short sentence, such as "As I understand it, Bolna provides a self-serve voice AI platform."

**Time words.** No template contains "recently", "currently", "last month", "a few days ago" or similar. The verifier flags any such word as `time` ("time word with no dated fact behind it"):
- `TIME_RE` (recently, lately, ago, last/this/next week/month/year, ...) is always flagged.
- `PRESENT_TIME_RE` (currently, right now, these days, ...) is allowed only when the profile has a dated, ongoing (start year, no end year) non-school education entry.

**Variation.** Every slot has three phrasings, chosen by `_variant`, a SHA-256 hash of the founder id and slot name. The same founder always gets the same draft, and different founders get different ones.

**Claims and "Facts used".** Each factual sentence produces `Claim`s `{sentence, fact_type, fact_ref, source, source_url}`. The source is the profile snippet or detail line, or the stored `founder.*`/`startup.*` field plus its URL.

`facts_used()` turns them into the chips the Emails screen shows:
- plain name claims are dropped
- duplicates are removed (a description phrase folds into the full-description chip)
- each chip is labelled by type: "Your skill", "Your project", "Your experience", "Shared focus", "Founder role", "Startup sector", and so on

The API returns them as `facts_used` on drafts and follow-ups.

**Verifier.** `verify()`, also exposed as `check()`, re-reads the final text and does not trust the generator. The allowed set (`allowed_facts`) is built only from profile fact values (including details), never raw CV text, plus the founder and startup fields. It flags:
- numbers, skills (from the skills taxonomy), cities, URLs and capitalised names (companies, institutions, projects) that are not in the allowed set
- CGPA/GPA mentions and phone numbers
- claims to have used the startup's product
- flattery clichés
- unsupported time words

It returns `faithful` and `unsupported[]`.

**Endpoints.**
- `POST /api/emails/generate` drafts for several founders and saves or replaces `drafted` outreach rows.
- `POST /api/emails/check` warns about edited text but never blocks it.
- `POST /api/emails/followup` uses `generate_followup` to draft a short nudge from the same facts.
- Setting an outreach row to `contacted` stamps `sent_at` and `follow_up_due` (5 days later).
- Test-send still delivers only to `MY_EMAIL`, adding the footer line "Intended recipient: <address> (<status>, confidence)".

Tests: `tests/test_email_gen.py` covers structure, hard rules, the verifier and the endpoints. `tests/test_email_proof.py` covers proof selection, paraphrase, time words, the description phrase, length, phrasings and chips.
