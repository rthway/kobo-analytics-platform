# Contributing

- Branch from `develop` as `feature/…` or `bugfix/…`; branch urgent production fixes from `main` as `hotfix/…`. `main` is what runs in production.
- Before a pull request: `ruff check app tests`, `ruff format app tests`, `mypy app`, `pytest`, `npm run build`, `npm test`.
- Database changes need a migration: `alembic revision --autogenerate -m "…"`. New tables need explicit grants to `kobo_app`, and row-level security if they hold personal data.
- Read records only through `app/datasets/query.py`. Add a case to `tests/test_isolation.py` for any new way of reading them.
- Never use real records in tests, screenshots or issues.
