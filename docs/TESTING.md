# Testing

| Suite | Covers | Run |
|---|---|---|
| Backend (144) | Real PostgreSQL as the restricted role: isolation, sign-in, imports, analytics, exports | `cd backend && python -m pytest -n 8` |
| Frontend (14) | Pages against a stubbed API | `cd frontend && npm test` |
| End to end (5 runs) | Browser, queue and worker; desktop, tablet, mobile | `cd frontend && npx playwright test` |

**Backend** needs PostgreSQL 16 with roles `kobo_owner` and `kobo_app`, and a superuser login. Set `TEST_DB_HOST=host:port`. It creates and drops databases named `kobo_test_*`; never point it at production.

**End to end** needs a running stack and `E2E_URL`, `E2E_EMAIL`, `E2E_PASSWORD` and `E2E_WORKBOOK` (create one with `python -m tests.workbook out.xlsx`). `E2E_CHANNEL=chrome` uses the installed Chrome. It adds synthetic records: use a test database.

Tests use synthetic data. One extra test reads the real workbook when it is present.

## Measured at 10,000 submissions and 50,000 children (laptop)

| Operation | Time |
|---|---|
| Read the workbook / save it (background) | 38 s / 17 s |
| National dashboard, uncached | 1.4 s |
| Municipality dashboard, uncached | 0.5 s |
| Page of records, first to last | 0.1-0.4 s |
| Data Explorer in Chrome with 5,000 / 20,000 / 100,000 rows a page (120,000 children) | 0.2 / 0.9 / 1.5 s |

## Known limits

- Docker images have not been built or scanned locally. Nginx configuration, backup, restore and all application code were run directly instead.
- Local runs used a Redis stand-in (fakeredis) and Celery's single-process mode, because Windows has no official Redis. CI uses the real ones.
- Not tested: more than 50,000 children, many simultaneous users, Safari and Firefox.
