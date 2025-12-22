# Contributing

Thanks for considering contributing!

## Quick start (development)

1. Fork the repo and create a feature branch from `dev`.
  - The repository uses **linear history** on `main` (no merge commits).
  - Please expect PRs to be merged via **Squash**.
2. Create and activate a virtual environment.
3. Install dependencies:

```bash
pip install -r requirements.txt
pip install -r requirements-dev.txt
```

4. Run tests:

```bash
pytest -q
```

## Project conventions

- Keep changes small and focused.
- Prefer clear logging over silent failures.
- Avoid committing runtime data:
  - `.env`
  - `*.session*`
  - `data/*.db` / `data/*.sqlite*`
  - `logs/`

## Pull requests

- Explain **what** changed and **why**.
- If behavior changes, describe the expected runtime impact.
- Ensure CI is green.

### Merge policy

- `main` is intended to stay clean and linear.
- Prefer opening PRs into `dev`; maintainers can then squash-merge into `main`.

## Reporting bugs

Please open an issue and include:
- OS + Python version
- How you ran the bot (command)
- Relevant log excerpt (redact secrets)
- Steps to reproduce
