# Nutrition Data Platform

Stores, checks, visualises and shares KoboToolbox nutrition-screening data. Each user sees only their own province, district, municipality or ward.

## Start locally

Needs Docker with Compose.

```sh
sh scripts/create-env.sh
docker compose up -d --build --wait
docker compose run --rm api python -m app.cli create-admin you@example.org "Your Name"
```

Open http://localhost:8080 and sign in with that email and the temporary password the last command prints. There is no default login; see the [administrator guide](docs/ADMIN_GUIDE.md).

API reference in development: `/api/docs`, or [docs/openapi.json](docs/openapi.json).

## Work on the code

```sh
cd backend  && pip install -r requirements-dev.txt && uvicorn app.main:app --reload   # needs PostgreSQL and Redis
cd frontend && npm ci && npm run dev                                                 # http://localhost:5173
```

## Documentation

| | |
|---|---|
| [Administrator guide](docs/ADMIN_GUIDE.md) | First login, users, roles, forgotten passwords, settings |
| [Dataset analysis](docs/DATASET_ANALYSIS.md) | What the source file contains, and its problems |
| [Data dictionary](docs/DATA_DICTIONARY.md) | Every column |
| [Import strategy](docs/IMPORT_STRATEGY.md) | Duplicates, updates, conflicts |
| [Architecture](docs/ARCHITECTURE.md) · [Database](docs/DATABASE_DESIGN.md) | How it works, and why |
| [Security](docs/SECURITY.md) | Threat model and remaining risks |
| [Deployment](docs/DEPLOYMENT.md) · [Testing](docs/TESTING.md) | Running it |

Never commit Excel files, exports, database dumps or `.env`. `.gitignore` blocks them.
