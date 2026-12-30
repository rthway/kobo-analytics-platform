"""Every demo user against every area: own subtree complete, everything else closed."""

import csv
import io
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.common.config import get_settings
from app.common.db import session_factory, system_session
from app.common.redis import get_redis
from app.demo import USERS, create_demo, email
from app.main import app
from app.models import Child, HealthWorker, Organization, Submission, User
from tests import workbook

ENTITIES = {"children": Child, "submissions": Submission, "health_workers": HealthWorker}


@pytest.fixture
def demo():
    """Demo data next to the seeded areas, with what is stored read directly from the database."""
    with system_session() as db:
        password = create_demo(db)
        orgs = {o.id: o for o in db.scalars(select(Organization))}
        stored = {
            name: {str(row.id): row.organization_id for row in db.scalars(select(model))}
            for name, model in ENTITIES.items()
        }
    root = next(o.id for o in orgs.values() if o.organization_type == "national")
    codes = {o.code: o.id for o in orgs.values()}

    def inside(area):
        return {o.id for o in orgs.values() if area in o.path}

    def expected(entity, area):
        return {row for row, org in stored[entity].items() if org in inside(area)}

    return SimpleNamespace(password=password, orgs=orgs, root=root, codes=codes, inside=inside, expected=expected)


@pytest.fixture
def sign_in(demo):
    clients = []

    def make(name):
        client = TestClient(app, raise_server_exceptions=False)
        clients.append(client)
        response = client.post("/api/auth/login", json={"email": email(name), "password": demo.password})
        assert response.status_code == 200, response.text
        client.headers["Authorization"] = f"Bearer {response.json()['access_token']}"
        get_redis().flushall()
        return client

    yield make
    for client in clients:
        client.close()


def ids(client, entity, **params):
    response = client.get(f"/api/data/{entity}", params={"page_size": 200} | params)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == len(body["items"])
    return {r["id"] for r in body["items"]}


def exported_names(client, **filters):
    body = {"entity": "health_workers", "file_format": "csv", "filters": filters}
    job = client.post("/api/exports", json=body)
    assert job.status_code == 202, job.text
    response = client.get(f"/api/exports/{job.json()['id']}/download")
    assert response.status_code == 200, response.text
    return list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))


@pytest.mark.parametrize("name", USERS)
def test_user_gets_all_of_their_own_area_and_nothing_else(demo, sign_in, name):
    client, code = sign_in(name), USERS[name][1]
    area = demo.codes[code] if code else demo.root
    assert demo.expected("children", area), "the demo area must contain records"

    for entity in ENTITIES:
        assert ids(client, entity) == demo.expected(entity, area), entity
    children = demo.expected("children", area)
    assert client.get("/api/analytics/dashboard").json()["totals"]["children"] == len(children)
    crosstab = client.get("/api/analytics/crosstab", params={"row": "sex", "column": "final_status"}).json()
    assert sum(c["count"] for c in crosstab) == len(children)
    assert len(exported_names(client)) == len(demo.expected("health_workers", area))
    assert {o["id"] for o in client.get("/api/organizations").json()} == {str(i) for i in demo.inside(area)}

    # Asking for each area by id: complete inside the subtree, "not found" outside it, parents included.
    for org in demo.orgs:
        get_redis().flushall()
        params = {"organization_id": str(org)}
        if org in demo.inside(area):
            for entity in ENTITIES:
                assert ids(client, entity, **params) == demo.expected(entity, org)
            total = client.get("/api/analytics/dashboard", params=params).json()["totals"]["children"]
            assert total == len(demo.expected("children", org))
        else:
            paths = [f"data/{e}" for e in ENTITIES] + ["analytics/dashboard", "analytics/geography"]
            for path in paths:
                extra = {"level": "municipality"} if path.endswith("geography") else {}
                assert client.get(f"/api/{path}", params=params | extra).status_code == 404, path
            body = {"entity": "children", "file_format": "csv", "filters": params}
            assert client.post("/api/exports", json=body).status_code == 404


@pytest.mark.parametrize("name", USERS)
def test_administrators_see_and_change_only_users_in_their_area(demo, sign_in, name):
    client, (role, code) = sign_in(name), USERS[name]
    area = demo.codes[code] if code else demo.root
    if role == "Data Viewer":
        assert client.get("/api/users").status_code == 403
        assert client.get("/api/audit-logs").status_code == 403
        return
    inside = {email(n) for n, (_, c) in USERS.items() if (demo.codes[c] if c else demo.root) in demo.inside(area)}
    assert {u["email"] for u in client.get("/api/users", params={"page_size": 100}).json()["items"]} == inside
    with session_factory()() as db:
        others = [u for u in db.scalars(select(User)) if u.email not in inside]
    for user in others:
        assert client.patch(f"/api/users/{user.id}", json={"is_active": False}).status_code == 404
        assert client.post(f"/api/users/{user.id}/reset-password").status_code == 404
    if code:
        actors = {a["user_email"] for a in client.get("/api/audit-logs", params={"page_size": 200}).json()["items"]}
        assert actors <= inside


def test_national_import_reaches_only_the_area_it_is_for(demo, sign_in, upload):
    before = demo.expected("submissions", demo.codes["demo_a2"])
    result = upload(sign_in("national"), [workbook.submission(("demo_a", "demo_a2", "demo_a2_east"))])
    assert result["inserted_records"] == 1
    assert len(ids(sign_in("district.a2"), "submissions")) == len(before) + 1
    assert ids(sign_in("district.a1"), "submissions") == demo.expected("submissions", demo.codes["demo_a1"])


@pytest.mark.parametrize("name", [n for n in USERS if n != "national"])
def test_local_users_cannot_import(demo, sign_in, name, tmp_path):
    content = workbook.write(tmp_path / "f.xlsx", [workbook.submission()]).read_bytes()
    response = sign_in(name).post("/api/imports", files={"file": ("f.xlsx", content)})
    assert response.status_code == 403


def test_demo_is_refused_in_production_and_when_repeated(demo, monkeypatch):
    with system_session() as db:
        with pytest.raises(SystemExit, match="already exist"):
            create_demo(db)
        monkeypatch.setattr(get_settings(), "environment", "production")
        with pytest.raises(SystemExit, match="production"):
            create_demo(db)
