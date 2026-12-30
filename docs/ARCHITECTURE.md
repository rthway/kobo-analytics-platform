# Architecture

```text
Browser ──HTTPS──> Nginx (React files, TLS, rate limits, headers) ──> API (FastAPI) ──> PostgreSQL
                                                                        │   ▲               ▲
                                                                        ▼   │ cache         │
                                                                       Redis ──queue──> Worker (imports, exports)
                                                                         ▲
                                                                        Beat (clean-up)        Backup (encrypted dumps)
```

## One codebase, separate processes

The brief suggested five services and asked to avoid needless complexity. API and worker run separately because they scale and fail differently. Identity, data, imports, analytics and exports are **modules**, not services: every one needs the user's area on every query. Splitting them would replace one database transaction and one security rule with network calls and copies of both. Each module has its own folder and router, so one can be extracted later if there is a reason.

| Module | Responsibility |
|---|---|
| `auth` | Sign-in, sessions, two-step verification, permission checks |
| `users`, `organizations` | Administration, area tree, scope rules |
| `datasets` | Columns, filters, masking: the shared query builder |
| `imports` | Reading, classifying and applying workbooks |
| `analytics`, `exports` | Aggregates; files |
| `audit`, `common` | Append-only log; configuration, database, health |

## How access is enforced

1. The token identifies a user and session. Both are re-checked in the database on every request, so changes apply immediately.
2. The user's areas come from the database, never from the request. A requested area can only narrow them; anything else returns 404.
3. Explorer, analytics and exports all build SQL in `datasets/query.py`, so there is one rule, not three.
4. PostgreSQL row-level security applies the same rule again.
5. Exports compute access when they run, and the download is refused if access has changed since.

## Other decisions

- **Tokens:** a 15-minute access token in memory; a rotating refresh token in an httpOnly, SameSite=Strict cookie. Reuse of an old refresh token ends the session.
- **Masking happens in SQL**, so hidden values never leave the database. Masked columns cannot be searched or sorted.
- **Nepali (BS) dates are calculated, never stored.** The database, API and web addresses use Gregorian dates; the date picker, reports and downloads convert them. Downloads add a "(BS)" column after every date, using the day in Nepal for times. BS month lengths follow no formula, so both sides use the same table for 2000-2090 BS (`bs_calendar.json`, taken from the MIT-licensed `nepali-datetime` package). It was compared with a second library: they differ by one day in 2062 (start of Jestha) and one in 2087 (start of Poush). Dates outside the table show no BS date. Check future years against the official calendar when it is published.
- **Dashboard cache keys include the user's areas** and a counter that every import increases.
- **Redis outage:** dashboards, browsing and sign-in keep working; new imports and exports return a clear error.
- **Adding another form:** submission storage, history, areas, users and audit are generic. A form with different repeat groups needs a mapping in `imports/parser.py`, a table and a migration.
