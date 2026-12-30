"""The critical requirement: nobody reads, changes or downloads data outside their area."""

import csv
import io

import pytest
from sqlalchemy import func, select, text

from app.common.db import session_factory, set_scope
from app.models import Child, HealthWorker, Submission, SubmissionRevision

CASES = [
    ("Super Administrator", "nepal", 4, {"Bhimeshwor Municipality", "Kalinchowk Municipality", "Bahudarmai"}),
    ("National Administrator", "nepal", 4, {"Bhimeshwor Municipality", "Kalinchowk Municipality", "Bahudarmai"}),
    ("Province Administrator", "bagmati", 3, {"Bhimeshwor Municipality", "Kalinchowk Municipality"}),
    ("District Administrator", "dolakha", 3, {"Bhimeshwor Municipality", "Kalinchowk Municipality"}),
    ("Municipality Administrator", "dolakha_bhimeshwor_m", 2, {"Bhimeshwor Municipality"}),
    ("Data Viewer", "dolakha_kalinchowk_m", 1, {"Kalinchowk Municipality"}),
    ("Province Administrator", "madhesh", 1, {"Bahudarmai"}),
]


def export_rows(client, **body):
    job = client.post("/api/exports", json={"entity": "children", "file_format": "csv"} | body).json()["id"]
    response = client.get(f"/api/exports/{job}/download")
    assert response.status_code == 200, response.text
    return list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))


@pytest.mark.parametrize(("role", "org", "children", "places"), CASES)
def test_every_read_path_returns_exactly_the_users_area(populated, login, role, org, children, places):
    client = login(role, org)
    records = client.get("/api/data/children").json()
    assert records["total"] == children
    assert {r["municipality"] for r in records["items"]} == places
    assert client.get("/api/analytics/dashboard").json()["totals"]["children"] == children
    by_place = client.get("/api/analytics/geography", params={"level": "municipality"}).json()
    assert {r["name"] for r in by_place} == places
    crosstab = client.get("/api/analytics/crosstab", params={"row": "sex", "column": "final_status"}).json()
    assert sum(c["count"] for c in crosstab) == children
    rows = export_rows(client)
    assert len(rows) == children
    assert {r["Municipality"] for r in rows} == places


@pytest.mark.parametrize("target", ["dolakha_kalinchowk_m", "dolakha", "bagmati", "nepal", "parsa_bahudarmai_m"])
def test_municipality_user_cannot_widen_scope_with_parameters(populated, login, target):
    client = login("Municipality Administrator", "dolakha_bhimeshwor_m")
    params = {"organization_id": str(populated[target])}
    for path in ("data/children", "data/submissions", "data/health_workers", "analytics/dashboard"):
        assert client.get(f"/api/{path}", params=params).status_code == 404, path
    body = {"entity": "children", "file_format": "xlsx", "filters": params}
    assert client.post("/api/exports", json=body).status_code == 404


def test_parent_user_can_narrow_to_a_descendant(populated, login):
    client = login("District Administrator", "dolakha")
    params = {"organization_id": str(populated["dolakha_kalinchowk_m"])}
    assert client.get("/api/data/children", params=params).json()["total"] == 1


def test_unknown_parameters_are_rejected(populated, login):
    client = login("Municipality Administrator", "dolakha_bhimeshwor_m")
    assert client.get("/api/data/children", params={"scope": str(populated["nepal"])}).status_code == 422


def test_multiple_assignments_are_combined(populated, login):
    client = login("Data Viewer", "dolakha_bhimeshwor_m", "parsa_bahudarmai_m")
    assert client.get("/api/data/children").json()["total"] == 3
    assert client.get("/api/analytics/dashboard").json()["totals"]["children"] == 3


def test_ward_user_sees_only_their_ward(populated, login):
    admin = login("Super Administrator", "nepal")
    parent = str(populated["dolakha_bhimeshwor_m"])
    for number in ("1", "2"):
        body = {"name": f"Ward {number}", "code": number, "organization_type": "ward", "parent_id": parent}
        assert admin.post("/api/organizations", json=body).status_code == 201
    assert login("Data Viewer", "1").get("/api/data/children").json()["total"] == 2
    assert login("Data Viewer", "2").get("/api/data/children").json()["total"] == 0
    # Moving records down to the ward keeps them visible to the municipality.
    assert login("Data Viewer", "dolakha_bhimeshwor_m").get("/api/data/children").json()["total"] == 2


def test_no_assignment_means_no_data(populated, login):
    client = login("Super Administrator")
    assert client.get("/api/data/children").json()["total"] == 0
    assert client.get("/api/analytics/dashboard").json()["totals"]["submissions"] == 0
    assert client.get("/api/organizations").json() == []


def test_dashboard_cache_is_not_shared_across_areas(populated, login):
    first = login("Data Viewer", "nepal").get("/api/analytics/dashboard").json()
    second = login("Data Viewer", "dolakha_kalinchowk_m").get("/api/analytics/dashboard").json()
    assert (first["totals"]["children"], second["totals"]["children"]) == (4, 1)


def test_filter_options_and_organizations_are_scoped(populated, login):
    client = login("Data Viewer", "dolakha_kalinchowk_m")
    assert client.get("/api/data/filter-options").json()["final_status"] == ["normal"]
    assert {o["code"] for o in client.get("/api/organizations").json()} == {"dolakha_kalinchowk_m"}


def test_exports_belong_to_their_creator_and_follow_access_changes(populated, login):
    owner = login("District Administrator", "dolakha")
    job = owner.post("/api/exports", json={"entity": "children", "file_format": "csv"}).json()["id"]
    assert login("Super Administrator", "nepal").get(f"/api/exports/{job}/download").status_code == 404
    admin = login("Super Administrator", "nepal")
    change = {"organization_ids": [str(populated["dolakha_kalinchowk_m"])]}
    assert admin.patch(f"/api/users/{owner.user_id}", json=change).status_code == 200
    assert owner.get(f"/api/exports/{job}/download").status_code == 403
    assert owner.get("/api/data/children").json()["total"] == 1  # effective immediately


@pytest.mark.parametrize("model", [Submission, Child, HealthWorker])
def test_postgres_row_level_security_without_any_application_filter(populated, model):
    with session_factory()() as db:
        assert db.scalar(select(func.count()).select_from(model)) == 0  # closed by default
        set_scope(db, [populated["dolakha_kalinchowk_m"]])
        assert db.scalar(select(func.count()).select_from(model)) == 1
        db.commit()  # settings are per transaction and must be re-applied
        assert db.scalar(select(func.count()).select_from(model)) == 1
    with session_factory()() as db:  # a pooled connection does not remember the last user
        assert db.scalar(select(func.count()).select_from(model)) == 0


def test_postgres_rejects_writes_outside_the_area(populated):
    with session_factory()() as db:
        set_scope(db, [populated["dolakha_kalinchowk_m"]])
        moved = db.execute(
            text("UPDATE submissions SET place = 'x' WHERE organization_id = :o"),
            {"o": populated["dolakha_bhimeshwor_m"]},
        )
        assert moved.rowcount == 0
        with pytest.raises(Exception, match="row-level security"):
            db.execute(text("UPDATE submissions SET organization_id = :o"), {"o": populated["dolakha_bhimeshwor_m"]})


def test_revisions_are_also_protected():
    with session_factory()() as db:
        assert db.scalar(select(func.count()).select_from(SubmissionRevision)) == 0
        enabled = text("SELECT count(*) FROM pg_class WHERE relrowsecurity AND relname = 'submission_revisions'")
        assert db.scalar(enabled) == 1
