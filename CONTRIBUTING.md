# Contributing

Thanks for your interest. Issues and pull requests are welcome.

## Setup

```bash
scripts/setup.sh    # Python 3.12+ virtualenv in backend/.venv, npm ci in frontend/, .env from .env.example
scripts/dev.sh      # backend on 127.0.0.1:8000, Vite on 127.0.0.1:5173
```

Mock mode needs no API key. Never commit `.env`, `data/` or real research material.

## Before opening a pull request

```bash
scripts/check.sh --e2e
```

This runs exactly what CI runs: Ruff (lint and format), Pytest, ESLint, `tsc`, Prettier, Vitest,
the production build and the Playwright tests.

- Add or update tests with every behaviour change. Workflow changes need a Pytest case in
  `backend/tests/test_workflow.py` or `test_recovery_and_limits.py`.
- Anything touching tools, approvals, file access or secrets needs a case in
  `backend/tests/test_security.py`.
- Record significant design changes as an ADR in `docs/decisions/`.
- Keep Mock-mode output clearly labelled as simulated, and never add fabricated citations to it.
- Use clear, imperative commit messages ("Add retry backoff to provider calls").

## Dependencies

- Python: edit `backend/pyproject.toml`, then regenerate the pins:
  ```bash
  python3.12 -m venv /tmp/lock && /tmp/lock/bin/pip install ./backend
  /tmp/lock/bin/pip freeze | grep -v '^research-os' > backend/requirements.lock
  backend/.venv/bin/pip install -e 'backend[dev]'
  backend/.venv/bin/pip freeze --exclude-editable | grep -v '^research-os' > backend/requirements-dev.lock
  ```
- Frontend: `npm install <pkg>` in `frontend/` updates `package-lock.json`.

## Code of conduct

Be respectful and constructive. Harassment of any kind is not tolerated.
