# GitHub release checklist

Items marked **(owner)** need a decision or credentials only the repository owner has.

## Before making the repository public

- [x] **(owner)** Fill in the copyright holder in `LICENSE` (Yuxuan Yan, 2026-12-05).
- [x] **(owner)** Confirm the repository URL used in the README and the sidebar link
      (`github.com/yx-yan/coralfish`).
- [x] `git ls-files` contains no `.env`, `data/`, `*.db`, uploads or private documents (2026-12-05).
- [x] Search history for secrets: `git log -p | grep -iE "sk-|api[_-]?key|token"` returns nothing real
      (2026-12-05: no keys, tokens, private keys, local paths or e-mail addresses in any commit).
- [x] `scripts/check.sh --e2e` passes on a clean clone (2026-12-06: 22 E2E passed).
- [x] `docker compose up --build` works on a clean clone (README Quick start, verbatim; 2026-12-06).
- [x] Screenshots in `docs/screenshots/` were regenerated from the current UI
      (`SCREENSHOTS=1 npm run test:e2e`) and show only synthetic data (2026-12-06; `demo.gif` comes
      from `scripts/demo-video.sh`).

## Repository settings

- [x] **(owner)** Create the GitHub repository and push `main`.
- [x] **(owner)** Enable private vulnerability reporting (Settings → Code security).
- [x] **(owner)** Enable Dependabot alerts; monthly version updates for `pip`, `npm` and GitHub
      Actions in `.github/dependabot.yml`.
- [x] **(owner)** Protect `main`: require the CI checks to pass (backend, frontend, e2e, docker).
- [x] Add a description, the website (if any) and topics: `multi-agent`, `human-in-the-loop`,
      `llm`, `fastapi`, `react`, `research-tools`.

## Release

- [x] Confirm CI is green on `main` (2026-12-06).
- [x] Verify at least one live provider with a real key (DeepSeek, 2026-12-04).
- [x] Tag `v0.1.0` and publish a GitHub release from `docs/releases/v0.1.0.md` (2026-12-06).
- [x] **(owner)** If this is a numbered showcase project, add it to the projects ledger and site (No. 010).
