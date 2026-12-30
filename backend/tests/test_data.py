import io

import pytest
import redis
from openpyxl import load_workbook

from tests.workbook import KALINCHOWK, child, submission


def test_personal_data_is_masked_without_permission(populated, login):
    viewer = login("Data Viewer", "nepal")
    for entity, keys in {
        "children": ("child_name", "guardian_mobile", "dob"),
        "submissions": ("place", "gps_latitude", "gps_longitude"),
        "health_workers": ("hw_name", "hw_mobile"),
    }.items():
        response = viewer.get(f"/api/data/{entity}")
        assert "Synthetic" not in response.text and "98" + "0" * 8 not in response.text
        assert all(row[k] == "***" for row in response.json()["items"] for k in keys)
    assert viewer.get("/api/data/children", params={"search": "Synthetic"}).json()["total"] == 0
    assert viewer.get("/api/data/children", params={"sort": "child_name"}).status_code == 403
    admin = login("Municipality Administrator", "dolakha_kalinchowk_m")
    assert admin.get("/api/data/children").json()["items"][0]["child_name"] == "Synthetic Child 1"
    assert admin.get("/api/data/children", params={"search": "synthetic"}).json()["total"] == 1


def test_exports_mask_the_same_columns(populated, login):
    viewer = login("Data Viewer", "nepal")
    job = viewer.post("/api/exports", json={"entity": "children", "file_format": "xlsx"}).json()["id"]
    sheet = load_workbook(io.BytesIO(viewer.get(f"/api/exports/{job}/download").content)).active
    rows = list(sheet.values)
    assert len(rows) == 5
    assert {r[rows[0].index("Child name")] for r in rows[1:]} == {"***"}


def test_paging_sorting_filtering_and_columns(populated, login):
    client = login("Super Administrator", "nepal")

    def get(**params):
        return client.get("/api/data/children", params=params)

    first, second = get(page_size=3).json(), get(page_size=3, page=2).json()
    assert (first["total"], len(first["items"]), len(second["items"])) == (4, 3, 1)
    assert not {r["id"] for r in first["items"]} & {r["id"] for r in second["items"]}
    muac = [float(r["muac_mm"]) for r in get(sort="muac_mm", direction="asc").json()["items"]]
    assert muac == sorted(muac) and muac[0] == 120
    assert get(final_status="mam").json()["total"] == 1
    assert get(sex="female", age_group="6-23").json()["total"] == 3
    assert get(date_from="2026-02-01").json()["total"] == 0
    assert set(get(columns=["sex"]).json()["items"][0]) == {"id", "sex"}
    assert client.get("/api/data/submissions", params={"final_status": "mam"}).json()["total"] == 1


@pytest.mark.parametrize(
    "params", [{"page_size": 100001}, {"page": 0}, {"sort": "raw"}, {"columns": "raw"}, {"sex": "x" * 200}, {"date_from": "x"}]
)  # fmt: skip
def test_invalid_queries_are_rejected(login, params):
    assert login("Super Administrator", "nepal").get("/api/data/children", params=params).status_code == 422


def test_large_pages_are_sent_in_parts_without_losing_rows(populated, login, monkeypatch):
    client = login("Super Administrator", "nepal")
    small = client.get("/api/data/children", params={"sort": "age_months"}).json()
    monkeypatch.setattr("app.datasets.router.CHUNK", 3)
    assert client.get("/api/data/children", params={"sort": "age_months", "page_size": 100_000}).json() == small
    empty = client.get("/api/data/children", params={"page_size": 100_000, "date_from": "2099-01-01"}).json()
    assert (empty["total"], empty["items"]) == (0, []) and empty["columns"] == small["columns"]


def test_sql_and_wildcards_in_input_are_plain_text(populated, login):
    client = login("Super Administrator", "nepal")
    for text in ("' OR 1=1 --", "%", "_%_"):
        assert client.get("/api/data/children", params={"search": text}).json()["total"] == 0
        assert client.get("/api/data/children", params={"sex": text}).json()["total"] == 0


def test_dashboard_numbers(login, upload):
    admin = login("Super Administrator", "nepal")
    upload(
        admin,
        [
            submission(
                children=[
                    child("1", final_status="sam", measured_before="yes"),
                    child("2", sex="male", age_months=30, dob=None, zscore="7"),
                ]
            ),
            submission(KALINCHOWK, program_date=None, children=[]),
            submission(KALINCHOWK, children=[child(final_status=None)]),
        ],
    )
    result = admin.get("/api/analytics/dashboard").json()
    assert result["totals"] == {
        "submissions": 3, "children": 3, "needs_attention": 1, "measured_before": 1, "quality_flagged": 1,
    }  # fmt: skip
    assert result["trend"] == [{"month": "2026-01", "children": 3, "attention": 1}]
    assert result["geography"]["level"] == "province"
    d = result["distributions"]
    assert d["sex"] == [{"value": "female", "count": 2}, {"value": "male", "count": 1}]
    assert d["age_group"] == [{"value": "6-23", "count": 2}, {"value": "24-59", "count": 1}]
    assert {r["value"]: r["count"] for r in d["final_status"]} == {"sam": 1, "normal": 1, None: 1}
    for rows in d.values():
        assert sum(r["count"] for r in rows) == 3
    assert result["quality_flags"] == [{"value": "zscore_implausible", "count": 1}]
    filtered = admin.get("/api/analytics/dashboard", params={"sex": "male"}).json()["totals"]
    assert (filtered["submissions"], filtered["children"]) == (1, 1)


def test_drill_down_levels(populated, login):
    client = login("Super Administrator", "nepal")
    for code, level, names in (
        ("bagmati", "district", {"Dolakha District"}),
        ("dolakha", "municipality", {"Bhimeshwor Municipality", "Kalinchowk Municipality"}),
        ("dolakha_kalinchowk_m", "ward", {"No ward registered"}),
    ):
        geography = client.get("/api/analytics/dashboard", params={"organization_id": str(populated[code])}).json()[
            "geography"
        ]
        assert (geography["level"], {r["name"] for r in geography["rows"]}) == (level, names)


def test_dashboard_refreshes_after_an_import_and_survives_redis_outage(login, upload, monkeypatch):
    def down():
        raise redis.ConnectionError

    admin = login("Super Administrator", "nepal")
    upload(admin, [submission()])
    assert admin.get("/api/analytics/dashboard").json()["totals"]["children"] == 1
    upload(admin, [submission()], days_later=1)
    assert admin.get("/api/analytics/dashboard").json()["totals"]["children"] == 2
    monkeypatch.setattr("app.common.redis.get_redis", down)
    assert admin.get("/api/analytics/dashboard").json()["totals"]["children"] == 2


def test_exports_neutralise_formulas_and_are_audited(login, upload):
    admin = login("Super Administrator", "nepal")
    upload(admin, [submission(children=[child(child_name="@SUM(1)")])])
    for file_format in ("csv", "xlsx"):
        body = {
            "entity": "children",
            "file_format": file_format,
            "filters": {"sex": "female"},
            "columns": ["child_name"],
        }
        job = admin.post("/api/exports", json=body).json()["id"]
        content = admin.get(f"/api/exports/{job}/download").content
        value = (
            content.decode("utf-8-sig").splitlines()[1]
            if file_format == "csv"
            else load_workbook(io.BytesIO(content)).active["A2"].value
        )
        assert value == "'@SUM(1)"
    entry = admin.get("/api/audit-logs", params={"action": "export.downloaded"}).json()["items"][0]
    assert entry["user_email"] == admin.email
    assert entry["details"]["row_count"] == 1 and entry["details"]["filters"] == {"sex": "female"}
    assert entry["details"]["organizations"] == ["Nepal"]


def test_errors_do_not_leak_details(login, monkeypatch):
    from app.analytics import service

    monkeypatch.setattr(service, "crosstab", lambda *a: 1 / 0)
    client = login("Super Administrator", "nepal")
    response = client.get("/api/analytics/crosstab", params={"row": "sex", "column": "caste"})
    assert response.status_code == 500 and response.json()["detail"] == "Something went wrong"
