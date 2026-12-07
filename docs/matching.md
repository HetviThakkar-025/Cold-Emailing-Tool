# Matching

`backend/app/services/matching.py` ranks every founder (joined with their startup) against the saved profile facts in `users_profile.facts_json`, and `GET /api/matches` serves the ranked list. The endpoint returns 409 when no profile exists and accepts `sector`, `city`, `status` and `q` filters; ranks are computed before filtering, so they stay stable.

The goal is to show the user why a founder is worth contacting, never just that they are. Each signal compares one profile fact, using its `source_snippet`, with one stored founder or startup field, using the URL it came from. `Founder.field_source_url()` returns the enrichment page for fields that enrichment filled. A reason with no profile snippet, no field or no source URL is dropped (`Reason.has_evidence`), so there is never a vague "similar background".

The signals:
- **`same_city` / `hometown`**: canonical city names via `cities.json`, so Bangalore matches Bengaluru.
- **`same_college`**:
  - `normalise_institution` and `institutions_match` treat "IIT Delhi" and "Indian Institute of Technology, Delhi" as the same college, but don't let a bare "IIT" match.
  - `is_school_level` skips Class X/XII, HSC, SSC and other school entries.
  - Only founders with education on record are considered.
- **`past_company`**: compares names after `normalise_company` strips suffixes such as Pvt Ltd and Labs.
- **`domain_fit`**:
  - `DomainFit` is a scikit-learn TF-IDF model (unigrams and bigrams) comparing the profile's skills, projects, interests and activities with the startup's description and sector.
  - It reports the top shared terms and the profile lines they came from.
- **`sector_interest`**: an interest matches the startup sector's keywords as whole words.
- **`role_fit`**: a small bonus for CTO or engineering founders. It needs a technical skill as evidence.

Scoring: points come from `SIGNAL_WEIGHTS`. The weights, `SECTOR_KEYWORDS` and the `DOMAIN_FIT_*` thresholds are hand-picked assumptions, not measurements. The score is the sum, capped at 100.

Ranking:
- `rank_founders` orders founders by score, then by number of reasons, then by id.
- The `connection` chip is the label of the strongest reason.
- `filter_matches` applies the query filters.
