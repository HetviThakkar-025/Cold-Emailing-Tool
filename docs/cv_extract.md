# CV extraction

`backend/app/services/cv_extract.py` turns an uploaded PDF CV into structured, editable `ProfileFacts`: name, email, city, education, companies, skills, interests and projects. It uses only pypdf and rules, with no ML and no network calls, so it runs locally and behaves predictably. Every fact stores `source_snippet`, the CV line it came from (or, for manual entry, the exact text the user typed), plus `source` (`cv`, `cv_link` for PDF hyperlinks, or `manual`). This lets the email generator use only facts that can be traced back to something the user actually wrote.

`_read_pdf()` reads each page once with pypdf and does three jobs:
- It collects the text and each text fragment's position (through a `visitor_text` callback).
- It raises `ScannedPdfError` if a page has no text.
- It reads the `/Link` annotations on every page (`/Annots` → `/A` → `/URI`). For each link it records the visible label under the link's rectangle and whether the link sits in the header area, meaning page 1 above the first section heading.

`classify_url()` sorts the links into `github_url` (a profile like `github.com/<user>`; repos, gists and pages such as `/features` don't count), `linkedin_url` (`linkedin.com/in/<id>`) and `portfolio_url` (any other web link, but only from the page-1 header area). It ignores `mailto:` and `tel:` links. `apply_links()` stores the first match of each as a fact with `source: "cv_link"` and the label as `source_snippet` (or the URL when the link has no visible text).

Phone numbers are never extracted or stored. `scrub_phones()` removes numbers with their "Mobile"/"Phone" labels from the extracted text, which is what gets stored as `raw_text`, and again in `_clean()` for every snippet. It leaves years, date ranges and other figures alone. The email fact's snippet is the address only.

The text pipeline is `extract_text()` → `_prepare()` → `_sectionize()` → `_join_wrapped()` → the field extractors:
- `_prepare()` removes bullets. Its `_clean()` helper strips icon glyph noise (for example "♂¶" from icon fonts) and link labels ("Source Code", "Live Link", plus "GitHub", "LinkedIn" and "Demo" when they sit between separators or icons) from both the parsed text and the snippets. "Tools: Git, GitHub" and prose such as "published on GitHub" are left alone.
- `_sectionize()` detects heading variants for Education, Experience, Projects, Skills and Interests, including letter-spaced headings ("S K I L L S") and inline forms ("Skills: …").
- `_join_wrapped()` joins a PDF line-wrap onto the bullet (or "Label:" line) above it, so snippets hold complete sentences. It does not join a line that looks like a new job or project header (separators, years, or a short title-case line).

The field extractors:
- `_extract_education()` takes the field without month or date tokens and records `start_year` and `end_year`; `end_year` is null for "Present". `year` is the end year if known, otherwise the start year.
- `_extract_companies()` handles "Role at Company", "Company | Role | dates", and a company line followed by a role line.
- `_extract_projects()` strips trailing link labels from project names. If a project has a "Tech:" line, `tech` is exactly that line's items: canonical names where the taxonomy knows them, otherwise as typed. Only without a Tech line does it fall back to tools found in the header and bullets.
- `_extract_skills()` keeps every item of the Skills section's "Category: a, b, c" lines. It canonicalises known items and keeps unknown ones as typed, with category `other`. Outside the Skills section it reads only experience and project lines, never the header or contact lines, and only picks up specific tools there. Entries marked `"generic": true` in `app/data/skills.json` (Machine Learning, Artificial Intelligence, AI Agents, REST APIs, …) are never inferred from free text.

Matching against the taxonomy:
- `match_skills()` matches against `app/data/skills.json`. The longest alias wins, and word boundaries stop "MySQL" from also giving "SQL" or "JavaScript" from giving "Java". Short ambiguous tokens such as Go, R, C, ML and REST only match with exact case, and there is no bare "AI" alias.
- `match_city()` matches against `app/data/cities.json`, looking only in the header or in lines labelled "Location" or "Address".

Companies and projects also keep `details`: the exact bullet or description lines under them (not tech lines), which the email engine uses for its proof sentence. `facts_from_manual()` builds the same shape from form fields, using one item per line with `|`-separated columns (companies `Company | Role | what you did`, projects `Name | tech | what you did`, several details separated by `;`); the education year column accepts "2024", "2020 - 2024" or "2023 - Present". `github_url`, `linkedin_url` and `portfolio_url` are checked with `classify_url()`, and the wrong kind of URL is rejected. `routers/profile.py` stores the full facts JSON in `users_profile.facts_json`, along with flat columns that include `github_url`, `linkedin_url` and `portfolio_url`.
