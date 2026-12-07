# Blockers

Items that could not be verified in this environment. None of them is a failing test.

## Docker image not built here
- `docker` is not available inside this WSL distro (Docker Desktop's WSL integration is off), so neither `Dockerfile` nor `render.yaml` has been exercised.
- What was verified instead:
  - the app starts on an empty database with no `.env`, seeds itself from `data/` (25 startups, 55 founders) and serves the built SPA;
  - test-send answers 503 "SMTP not configured".
- To verify: enable WSL integration in Docker Desktop (or use PowerShell), then run `docker build -t proofr .` and `docker run --rm -p 8000:8000 proofr`, and open http://localhost:8000.
- Note: `frontend/package-lock.json` was not regenerated here, so it may be out of sync with `package.json`. The Docker build deletes the lockfile inside the image and runs `npm install` (never `npm ci`), so Linux resolves its own native binaries; the repo's lockfile is untouched. Running `npm install` in `frontend/` on Windows updates the local lockfile.

## Screens not checked in a browser
- There is no browser in WSL. TypeScript (`tsc --noEmit`) and `vite build` pass in `~/proofr-fe-check`, and every route returns the SPA. Layout, focus order and the widths at 1024px and 1280px (Emails without sideways scroll, People role column on one line, Tracker's six columns) still need a visual pass.
