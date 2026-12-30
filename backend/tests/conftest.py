import os
import tempfile
import uuid
from pathlib import Path

# Configuration must be in place before the application is imported.
WORKER_ID = os.environ.get("PYTEST_XDIST_WORKER", "main")
HOST = os.environ.get("TEST_DB_HOST", "127.0.0.1:5432")
ADMIN = os.environ.get("TEST_ADMIN_URL", f"postgresql+psycopg://postgres@{HOST}/postgres")
OWNER = os.environ.get("TEST_OWNER", "kobo_owner")
APP = os.environ.get("TEST_APP", "kobo_app")
NAME = f"kobo_test_{WORKER_ID}"
os.environ |= {
    "ENVIRONMENT": "test",
    "DATABASE_URL": f"postgresql+psycopg://{APP}@{HOST}/{NAME}",
    "MIGRATION_DATABASE_URL": f"postgresql+psycopg://{OWNER}@{HOST}/{NAME}",
    "STORAGE_DIR": tempfile.mkdtemp(prefix="kobo-test-"),
    "CELERY_EAGER": "true",
    "COOKIE_SECURE": "false",
    "LOGIN_RATE_PER_MINUTE": "20",
    "SECRET_KEY": "test-secret-key-that-is-long-enough-for-tests",
}

import fakeredis
import pytest
import redis
from sqlalchemy import create_engine, text

_server = fakeredis.FakeServer()
redis.Redis.from_url = lambda *a, **k: fakeredis.FakeRedis(server=_server, decode_responses=True)

from alembic.config import Config
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import select

from alembic import command
from app.cli import seed
from app.common import security
from app.common.db import get_engine, session_factory, system_session
from app.main import app
from app.models import Organization, Role, User
from tests import workbook

security._hasher = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)  # speed only
PASSWORD = "Correct-Horse-42"
PASSWORD_HASH = security.hash_password(PASSWORD)
TABLES = (
    "submissions, children, health_workers, submission_revisions, import_errors, import_batches, dataset_fields,"
    " export_jobs, users, user_sessions, organizations, roles, permissions, datasets, application_settings"
)


@pytest.fixture(scope="session", autouse=True)
def database():
    admin = create_engine(ADMIN, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE IF EXISTS {NAME} WITH (FORCE)"))
        c.execute(text(f"CREATE DATABASE {NAME} OWNER {OWNER}"))
    command.upgrade(Config(Path(__file__).parent.parent / "alembic.ini"), "head")
    yield
    get_engine().dispose()
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE IF EXISTS {NAME} WITH (FORCE)"))


@pytest.fixture(autouse=True)
def clean(database):
    redis.Redis.from_url().flushall()
    owner = create_engine(os.environ["MIGRATION_DATABASE_URL"])
    with owner.begin() as c:
        c.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    owner.dispose()
    with system_session() as db:
        seed(db)


@pytest.fixture
def anonymous():
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def orgs():
    with session_factory()() as db:
        return {o.code: o.id for o in db.scalars(select(Organization))}


@pytest.fixture
def other_province(orgs):
    """Madhesh > Parsa > Bahudarmai, next to the seeded Bagmati branch."""
    from app.organizations.service import create

    with system_session() as db:
        parent = db.get(Organization, orgs["nepal"])
        for name, code, kind in (
            ("Madhesh", "madhesh", "province"),
            ("Parsa", "parsa", "district"),
            ("Bahudarmai", "parsa_bahudarmai_m", "municipality"),
        ):
            parent = create(db, name=name, code=code, organization_type=kind, parent=parent, aliases=[])
            orgs[code] = parent.id
        db.commit()
    return orgs


@pytest.fixture
def login():
    """login('District Administrator', 'dolakha') -> signed-in client."""
    clients = []

    def make(role, *codes, email=None):
        email = email or f"{uuid.uuid4().hex[:10]}@example.org"
        with session_factory()() as db:
            user = User(
                email=email,
                full_name=f"Test {role}",
                password_hash=PASSWORD_HASH,
                must_change_password=False,
                roles=[db.scalars(select(Role).where(Role.name == role)).one()],
                organizations=list(db.scalars(select(Organization).where(Organization.code.in_(codes)))),
            )
            db.add(user)
            db.commit()
        client = TestClient(app, raise_server_exceptions=False)
        response = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
        assert response.status_code == 200, response.text
        client.headers["Authorization"] = f"Bearer {response.json()['access_token']}"
        client.email, client.user_id = email, client.get("/api/auth/me").json()["id"]
        clients.append(client)
        redis.Redis.from_url().flushall()  # tests sign in far faster than people do
        return client

    yield make
    for client in clients:
        client.close()


def accept_suggestions(client, batch, change=None):
    """Confirm the suggested field matches, optionally after change(mapping)."""
    layout = client.get(f"/api/imports/{batch}").json()["layout"]
    sheets = {s["name"]: s["suggested"] for s in layout["sheets"]}
    mapping = {k: {"sheet": name, "fields": sheets[name][k]} for k, name in layout["selected"].items()}
    if change:
        change(mapping)
    return client.put(f"/api/imports/{batch}/mapping", json=mapping)


@pytest.fixture
def upload(tmp_path):
    def run(client, submissions, mode="upsert", create=False, confirm=True, change=None, **options):
        path = workbook.write(tmp_path / f"{uuid.uuid4()}.xlsx", submissions, **options)
        response = client.post("/api/imports", files={"file": ("export.xlsx", path.read_bytes())})
        assert response.status_code == 202, response.text
        batch = response.json()["id"]
        response = accept_suggestions(client, batch, change)
        assert response.status_code == 202, response.text
        if confirm:
            body = {"mode": mode, "create_missing_organizations": create}
            response = client.post(f"/api/imports/{batch}/confirm", json=body)
            assert response.status_code == 202, response.text
        return client.get(f"/api/imports/{batch}").json()

    return run


@pytest.fixture
def populated(login, upload, other_province):
    """2 children in Bhimeshwor, 1 in Kalinchowk, 1 in Bahudarmai (another province)."""
    from tests.workbook import KALINCHOWK, child, submission

    admin = login("Super Administrator", "nepal")
    result = upload(
        admin,
        [
            submission(children=[child("1"), child("2", sex="male", final_status="mam", muac=120, muac_status="mam")]),
            submission(KALINCHOWK, ward=3),
            submission(("madhesh", "parsa", "parsa_bahudarmai_m"), ward=2),
        ],
    )
    assert result["inserted_records"] == 3, result
    return other_province
