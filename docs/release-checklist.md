# GitHub release checklist

Items marked **(owner)** need a decision or credentials only the repository owner has.

## Before making the repository public

- [ ] **(owner)** Fill in the copyright holder in `LICENSE` (currently `[COPYRIGHT HOLDER]`).
- [ ] **(owner)** Confirm the repository URL used in the README and the sidebar link
      (`github.com/yx-yan/research-os`).
- [ ] `git ls-files` contains no `.env`, `data/`, `*.db`, uploads or private documents.
- [ ] Search history for secrets: `git log -p | grep -iE "sk-|api[_-]?key|token"` returns nothing real.
- [ ] `scripts/check.sh --e2e` passes on a clean clone.
- [ ] `docker compose up --build` works on a clean clone (README Quick start, verbatim).
- [ ] Screenshots in `docs/screenshots/` were regenerated from the current UI
      (`SCREENSHOTS=1 npm run test:e2e`) and show only synthetic data.

## Repository settings

- [ ] **(owner)** Create the GitHub repository and push `main`.
- [ ] **(owner)** Enable private vulnerability reporting (Settings → Code security).
- [ ] **(owner)** Enable Dependabot alerts; consider Dependabot version updates for `pip`, `npm`
      and GitHub Actions.
- [ ] **(owner)** Protect `main`: require the CI checks to pass.
- [ ] Add a description, the website (if any) and topics: `multi-agent`, `human-in-the-loop`,
      `llm`, `fastapi`, `react`, `research-tools`.

## Release

- [ ] Confirm CI is green on `main`.
- [ ] **(owner)** Verify at least one live provider with a real key and update the verification
      status in `docs/providers.md` and the README (optional for v0.1.0, but say which).
- [ ] Tag `v0.1.0` and publish a GitHub release from `docs/releases/v0.1.0.md`.
- [ ] **(owner)** If this is a numbered showcase project, add it to the projects ledger and site.
