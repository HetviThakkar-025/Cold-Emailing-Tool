# Frontend

`frontend/` is a React + TypeScript single-page app built with Vite. It uses Tailwind CSS v4, React Router, TanStack Query and lucide-react icons. The aim is that every claim Proofr makes about the user or a founder can be inspected on screen.

The look is calm and editorial:
- a warm off-white background, near-black text and one deep-teal accent;
- a system serif stack for page titles and a system sans for UI;
- no gradients and no web fonts;
- visible focus rings everywhere, keyboard-reachable tooltips, and a drawer with a focus trap.

The UI primitives in `src/components/ui` are hand-written in shadcn style; the shadcn CLI was not used. `Layout` provides the left sidebar (Profile, People, Emails, Tracker). `States` provides the skeleton, empty and error-with-retry states that every screen uses.

The screens (`src/pages`):
- **Profile (`/`)**:
  - Step one is a CV drop zone (or the "Enter manually" form). It shows the scanned-PDF, size and type errors as alerts.
  - Step two, "Tell us more", collects city, hometown, interests and activities as chips.
  - "What we read" (`FactsPanel`) lists the extracted facts by group. You can edit or remove each one, and hovering or focusing it shows its source snippet. Edited facts become `manual` with the typed text as their snippet.
  - Continue saves through `PUT /api/profile`. "Delete my data" calls `DELETE /api/me`.
- **People (`/people`)**:
  - The ranked list from `GET /api/matches`, with server-side search, sector, city and email-status filters and client-side sorting.
  - Each row has a connection chip naming the specific reason ("Shares: NLP, LLMs", "Same city: Ahmedabad"), a smaller chip for a second reason, and an email badge with a legend.
  - Checkboxes feed a sticky bulk bar whose "Generate emails" button calls `POST /api/emails/generate` and opens Emails with those drafts.
  - Clicking a row opens `/people/:id`.
- **Founder drawer**: details, startup description, source links with primary/secondary badges, "Why relevant" (each reason with its "you" snippet, "them" field and source URL), and ranked email candidates. Unverified addresses carry a warning. A Draft email button is included.
- **Emails (`/emails`)**:
  - A split pane with a subject and body editor, a live word count and a faithfulness badge.
  - "Check" calls `POST /api/emails/check` and lists unsupported claims inline as warnings that never block. "Facts used" chips come from the server's `facts_used` (de-duplicated, no plain name chips, each labelled by type, such as "Your project" or "Founder role") and show their source on hover.
  - Save, Send test to myself (with the SMTP-not-configured message), Mark as contacted, and prev/next navigation.
- **Tracker (`/tracker`)**:
  - A stats strip and a six-column board where a status dropdown moves cards.
  - Each card has notes ("Saved when you click away") and a follow-up due or overdue badge. The six columns fit at 1280px; narrower windows scroll the board, with a visible hint.
  - "Draft follow-up" calls `POST /api/emails/followup`.

Data flow:
- `src/lib/api.ts` is the typed client for every endpoint. Its types mirror `backend/app/schemas.py`. Every failure throws an `ApiError` with the HTTP status.
- Every request sends `X-Session-Id`, a random UUID kept in localStorage by `src/lib/session.ts`. The backend scopes the profile, matches and outreach to it.
- `src/lib/queries.ts` holds the React Query hooks and cache keys:
  - Saving the profile invalidates matches.
  - Generating emails or patching outreach invalidates the outreach list.
  - The generator's output (claims and `facts_used`) is kept per outreach id in sessionStorage, so the Emails screen can show "Facts used".
- 4xx errors are not retried. A 409 from matches means there is no profile yet, and the screens turn it into a "go to Profile" empty state.
- The dev server proxies `/api` to `127.0.0.1:8000`. In production FastAPI serves `frontend/dist` with an SPA fallback, so deep links such as `/people/12` work.

Layout: there is no fixed minimum width. Emails stacks its draft and recipient panes below 1280px, grid children use `min-w-0`, and closed tooltips use `display: none` so they never widen the page.
