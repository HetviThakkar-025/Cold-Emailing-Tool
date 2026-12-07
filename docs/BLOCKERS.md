# Blockers

Items that could not be verified in this environment. None of them is a failing test.

## Docker image not built here
- `docker` is not available inside this WSL distro (Docker Desktop's WSL integration is off), so neither `Dockerfile` nor `render.yaml` has been exercised.
- What was verified instead:
  - the app starts on an empty database with no `.env`, seeds itself from `data/` (25 startups, 55 founders) and serves the built SPA;
  - test-send answers 503 "SMTP not configured".
- To verify: enable WSL integration in Docker Desktop (or use PowerShell), then run `docker build -t proofr .` and `docker run --rm -p 8000:8000 proofr`, and open http://localhost:8000.
- Note: `frontend/package-lock.json` was not regenerated, so it is now out of sync with `package.json` (new `react-router` and `@tanstack/react-query`). The Docker build falls back from `npm ci` to `npm install`. Running `npm install` in `frontend/` on Windows updates the lockfile.

## Screens not checked in a browser
- There is no browser in WSL. TypeScript (`tsc --noEmit`) and `vite build` pass in `~/proofr-fe-check`, and every route returns the SPA. Layout, focus order and the 1024px width still need a visual pass.
