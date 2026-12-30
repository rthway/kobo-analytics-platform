import io
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.auth.permissions import ROLES
from app.cli import seed
from app.common.config import get_settings
from app.common.db import system_session
from app.imports import service
from app.imports.parser import parse
from app.models import Child, HealthWorker, ImportBatch, Organization, Permission, Role, Submission, SubmissionRevision
from tests.conftest import accept_suggestions
from tests.workbook import BHIMESHWOR, KALINCHOWK, child, edited, submission, write

PARSA = ("madhesh", "parsa", "parsa_bahudarmai_m")


@pytest.fixture
def admin(login):
    return login("Super Administrator", "nepal")


def count(model):
    with system_session() as db:
        return db.scalar(select(func.count()).select_from(model))


def test_preview_writes_nothing_and_shows_no_personal_data(admin, upload):
    result = upload(admin, [submission(), submission(KALINCHOWK)], confirm=False)
    assert result["status"] == "ready"
    counts = result["preview"]["counts"]
    assert (counts["total"], counts["new"], counts["valid"], counts["children"]) == (2, 2, 2, 2)
    assert "Synthetic" not in str(result)
    assert count(Submission) == 0


def test_insert_stores_typed_values_and_originals(admin, upload):
    batch = upload(admin, [submission()])["id"]
    with system_session() as db:
        s, c = db.scalars(select(Submission)).one(), db.scalars(select(Child)).one()
    assert s.submission_time == datetime(2026, 1, 5, 4, 25, tzinfo=UTC)
    assert s.started_at == datetime(2026, 1, 5, 4, 15, tzinfo=UTC)  # 10:00 in Nepal
    assert float(c.zscore) == -0.4 and c.raw["zscore"] == "-0.4"  # text in the source
    assert c.quality_flags == []
    assert not list(get_settings().uploads_dir.glob(f"{batch}*"))  # no leftover copy of personal data


def test_reimporting_the_same_data_changes_nothing(admin, upload):
    data = [submission(), submission(KALINCHOWK)]
    upload(admin, data)
    again = upload(admin, data, days_later=1)
    assert (again["inserted_records"], again["updated_records"], again["skipped_records"]) == (0, 0, 2)
    assert (count(Submission), count(Child), count(SubmissionRevision)) == (2, 2, 0)


def test_edited_submission_is_updated_not_duplicated_and_history_is_kept(admin, upload):
    original = submission()
    upload(admin, [original])
    changed = edited(original, weight=10)
    preview = upload(admin, [changed], days_later=1, confirm=False)
    assert preview["preview"]["counts"]["updated"] == 1
    admin.post(f"/api/imports/{preview['id']}/cancel")
    result = upload(admin, [changed], days_later=2)
    assert result["updated_records"] == 1
    assert (count(Submission), count(Child), count(HealthWorker)) == (1, 1, 1)
    with system_session() as db:
        assert db.scalars(select(Child.weight_kg)).one() == 10
        snapshot = db.scalars(select(SubmissionRevision)).one().snapshot
    assert float(snapshot["children"][0]["weight_kg"]) == 9


def test_insert_only_mode_never_updates(admin, upload):
    original = submission()
    upload(admin, [original])
    result = upload(admin, [edited(original, weight=10), submission()], mode="insert_only", days_later=1)
    assert (result["inserted_records"], result["updated_records"], result["skipped_records"]) == (1, 0, 1)
    with system_session() as db:
        assert 10 not in db.scalars(select(Child.weight_kg)).all()


def test_older_export_never_overwrites_newer_data(admin, upload):
    v1 = submission()
    v2 = edited(v1, weight=10)
    upload(admin, [v2], days_later=5)
    result = upload(admin, [v1], days_later=1)
    assert (result["updated_records"], result["skipped_records"]) == (0, 1)
    assert result["issues"][0]["code"] == "not_newer"
    # A later export that merely confirms v2 also makes everything before it stale.
    upload(admin, [v2], days_later=9)
    assert upload(admin, [v1], days_later=7)["updated_records"] == 0


def test_duplicates_inside_one_file(admin, upload):
    s = submission()
    result = upload(admin, [s, s])
    assert (result["inserted_records"], result["failed_records"]) == (1, 1)
    assert "duplicate_in_file" in {i["code"] for i in result["issues"]}
    assert count(Child) == 1


def test_bad_rows_are_reported_and_good_rows_imported(admin, upload):
    rows = [
        submission(),
        submission(_uuid=None, **{"meta/rootUuid": None}),
        submission(palika=None),
        submission(province="बागमती"),
        submission(children=[child("1"), child("1")]),
        submission(children=[child("1", weight="heavy")]),
    ]
    result = upload(admin, rows)
    assert (result["inserted_records"], result["failed_records"]) == (2, 4)
    codes = {i["code"] for i in result["issues"]}
    assert {"missing_value", "label_not_code", "duplicate_child", "invalid_value", "orphan"} <= codes
    report = admin.get(f"/api/imports/{result['id']}/errors.csv").text
    assert "heavy" not in report and "duplicate_child" in report
    with system_session() as db:  # unreadable optional value: empty, original kept
        assert "heavy" in [c.raw["weight"] for c in db.scalars(select(Child)) if c.weight_kg is None]


def test_unknown_areas_are_reported_then_created_only_on_request(admin, upload):
    preview = upload(admin, [submission(PARSA, ward=1)], confirm=False)
    assert preview["preview"]["counts"]["geography_failures"] == 1
    assert preview["preview"]["missing_organizations"] == [{"type": "province", "path": ["madhesh"]}]
    admin.post(f"/api/imports/{preview['id']}/cancel")
    assert upload(admin, [submission(PARSA)], days_later=1)["failed_records"] == 1
    result = upload(admin, [submission(PARSA, ward=1)], create=True, days_later=2)
    assert result["inserted_records"] == 1
    with system_session() as db:
        org = db.scalars(select(Organization).where(Organization.code == "parsa_bahudarmai_m")).one()
        assert org.name == "Bahudarmai M" and len(org.path) == 4


def test_alias_maps_a_different_spelling(admin, upload, orgs):
    change = {"aliases": ["dolakha_kalinchok_rm"]}
    admin.patch(f"/api/organizations/{orgs['dolakha_kalinchowk_m']}", json=change)
    assert upload(admin, [submission(("Bagmati", "DOLAKHA", "dolakha kalinchok rm"))])["inserted_records"] == 1


def test_importers_are_limited_to_their_area(login, upload, other_province):
    district = login("National Administrator", "dolakha")
    result = upload(district, [submission(), submission(PARSA)])
    assert (result["inserted_records"], result["failed_records"]) == (1, 1)
    assert result["issues"][0]["code"] == "outside_scope"


def test_a_record_cannot_be_pulled_in_from_another_area(login, upload, other_province):
    s = submission(PARSA)
    upload(login("Super Administrator", "nepal"), [s])
    stolen = edited(s)
    stolen["main"] |= dict(zip(("province", "district", "palika"), BHIMESHWOR, strict=True))
    result = upload(login("National Administrator", "dolakha"), [stolen], days_later=1)
    assert (result["updated_records"], result["failed_records"]) == (0, 1)


@pytest.mark.parametrize("role", ROLES)
def test_only_super_and_national_administrators_can_import(login, tmp_path, role):
    client = login(role, "nepal")
    content = write(tmp_path / "f.xlsx", [submission()]).read_bytes()
    status = client.post("/api/imports", files={"file": ("f.xlsx", content)}).status_code
    allowed = role in ("Super Administrator", "National Administrator")
    assert status == (202 if allowed else 403)
    assert client.get("/api/imports").status_code == (200 if allowed else 403)


def test_seed_removes_import_from_roles_of_older_installations(login):
    client = login("District Administrator", "dolakha")
    with system_session() as db:
        role = db.scalars(select(Role).where(Role.name == "District Administrator")).one()
        role.permissions.append(db.get(Permission, "import.run"))
        db.commit()
    assert client.get("/api/imports").status_code == 200
    with system_session() as db:
        seed(db)
    assert client.get("/api/imports").status_code == 403


def test_importer_without_organization_rights_cannot_create_areas(admin, login, upload):
    assert admin.post("/api/roles", json={"name": "Importer", "permissions": ["import.run"]}).status_code == 201
    district = login("Importer", "dolakha")
    batch = upload(district, [submission()], confirm=False)["id"]
    body = {"mode": "upsert", "create_missing_organizations": True}
    assert district.post(f"/api/imports/{batch}/confirm", json=body).status_code == 403


def zipped(**files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(name.replace("__", "/"), content)
    return buffer.getvalue()


def test_malicious_and_wrong_files_are_rejected(admin, monkeypatch, tmp_path):
    def send(name, content):
        response = admin.post("/api/imports", files={"file": (name, content)})
        if response.status_code != 202:
            return response.status_code
        result = admin.get(f"/api/imports/{response.json()['id']}").json()
        assert result["status"] == "failed", result
        return result["error"]

    assert send("a.xls", b"x") == 422
    assert send("a.xlsx", b"MZ not a workbook") == 422
    assert "not an Excel" in send("a.xlsx", zipped(readme="x"))
    basic = {"[Content_Types].xml": "<x/>", "xl__workbook.xml": "<x/>"}
    assert "macros" in send("a.xlsx", zipped(**basic, **{"xl__vbaProject.bin": "x"}))
    assert "damaged" in send("a.xlsx", zipped(**basic))
    monkeypatch.setattr(get_settings(), "max_uncompressed_mb", 1)
    assert "too large" in send("a.xlsx", zipped(**basic, bomb="0" * 5_000_000))
    monkeypatch.undo()
    missing = write(tmp_path / "m.xlsx", [submission()], drop=("_submission_time",)).read_bytes()
    assert "_submission_time" in send("a.xlsx", missing)
    monkeypatch.setattr(get_settings(), "max_upload_mb", 0)
    assert send("a.xlsx", missing) == 413


def test_same_file_cannot_be_processed_twice_at_once(admin, tmp_path):
    content = write(tmp_path / "f.xlsx", [submission()]).read_bytes()
    first = admin.post("/api/imports", files={"file": ("f.xlsx", content)}).json()["id"]
    assert admin.post("/api/imports", files={"file": ("f.xlsx", content)}).status_code == 409
    body = {"mode": "upsert"}
    assert admin.post(f"/api/imports/{first}/confirm", json=body).status_code == 409  # fields not matched yet
    assert accept_suggestions(admin, first).status_code == 202
    assert admin.post(f"/api/imports/{first}/confirm", json=body).status_code == 202
    assert admin.post(f"/api/imports/{first}/confirm", json=body).status_code == 409
    assert count(Submission) == 1


def test_failed_import_rolls_back_completely(admin, upload, monkeypatch):
    monkeypatch.setattr(service, "register_fields", lambda *a: 1 / 0)
    result = upload(admin, [submission(PARSA), submission()], create=True)
    assert result["status"] == "failed" and "Nothing was saved" in result["error"]
    assert (count(Submission), count(Child)) == (0, 0)
    with system_session() as db:
        assert db.scalar(select(func.count()).where(Organization.code == "madhesh")) == 0


def test_quality_flags(admin, upload):
    children = [
        child("1", zscore="10.1"),
        child("2", zscore="-2.6"),
        child("3", age_months=30),
        child("4", muac=14),
        child("5", muac=None, zscore=None),
        child("6"),
    ]
    upload(admin, [submission(children=children)])
    with system_session() as db:
        flags = {c.child_sn: c.quality_flags for c in db.scalars(select(Child))}
    assert flags == {
        "1": ["zscore_implausible"],
        "2": ["status_contradicts_zscore"],
        "3": ["age_contradicts_dob"],
        "4": ["muac_implausible"],
        "5": ["no_measurement"],
        "6": [],
    }


def send(client, tmp_path, submissions, **options):
    content = write(tmp_path / "m.xlsx", submissions, **options).read_bytes()
    return client.post("/api/imports", files={"file": ("m.xlsx", content)}).json()["id"]


def test_fields_must_be_matched_before_anything_is_read_or_saved(admin, tmp_path):
    batch = send(admin, tmp_path, [submission()])
    result = admin.get(f"/api/imports/{batch}").json()
    assert (result["status"], result["preview"], result["field_mapping"]) == ("matching", None, None)
    child_sheet = next(s for s in result["layout"]["sheets"] if s["name"] == result["layout"]["selected"]["child"])
    assert child_sheet["suggested"]["child"]["weight"] == "weight"
    types = {c["name"]: c["type"] for c in child_sheet["columns"]}
    assert (types["weight"], types["zscore"], types["dob"], types["sex"]) == ("number", "number", "date", "text")
    assert types["previous_status"] == "empty"
    assert "Synthetic" not in str(result) and "9800000000" not in str(result)  # column names only, no values
    assert count(Submission) == 0


def test_renamed_columns_are_matched_by_hand_and_remembered(admin, upload):
    rename = {"weight": "Body mass", "sex": "Gender"}

    def by_hand(mapping):
        fields = mapping["child"]["fields"]
        assert "weight" not in fields and fields["sex"] == "Gender"  # similar names are suggested, others are not
        fields["weight"] = "Body mass"

    assert upload(admin, [submission()], rename=rename, change=by_hand)["inserted_records"] == 1
    with system_session() as db:
        c = db.scalars(select(Child)).one()
    assert (float(c.weight_kg), c.sex, c.raw["Body mass"]) == (9, "female", 9)

    def remembered(mapping):
        assert mapping["child"]["fields"]["weight"] == "Body mass"

    assert upload(admin, [submission()], rename=rename, change=remembered)["inserted_records"] == 1


def test_correcting_a_match_updates_stored_records_from_a_newer_export(admin, upload):
    data = [submission()]
    upload(admin, data, change=lambda m: m["child"]["fields"].pop("weight"))
    with system_session() as db:
        assert db.scalars(select(Child.weight_kg)).one() is None
    assert upload(admin, data, days_later=1)["updated_records"] == 1
    with system_session() as db:
        assert float(db.scalars(select(Child.weight_kg)).one()) == 9
    assert upload(admin, data, days_later=2)["skipped_records"] == 1


def test_matches_can_be_changed_after_the_preview_but_not_after_confirming(admin, upload):
    batch = upload(admin, [submission()], confirm=False)["id"]
    swap = accept_suggestions(admin, batch, lambda m: m["child"]["fields"].update(height="weight", weight="height"))
    assert swap.status_code == 202
    assert admin.post(f"/api/imports/{batch}/confirm", json={"mode": "upsert"}).status_code == 202
    with system_session() as db:
        assert float(db.scalars(select(Child.weight_kg)).one()) == 75
    assert accept_suggestions(admin, batch).status_code == 409


def test_invalid_matches_are_refused(admin, login, tmp_path):
    batch = send(admin, tmp_path, [submission()])

    def attempt(change):
        response = accept_suggestions(admin, batch, change)
        assert response.status_code == 422, response.text
        return str(response.json()["detail"])

    assert "province" in attempt(lambda m: m["submission"]["fields"].pop("province"))
    assert "more than one" in attempt(lambda m: m["child"]["fields"].update(weight="height"))
    assert "unknown" in attempt(lambda m: m["child"]["fields"].update(weight="no such column"))
    assert "unknown" in attempt(lambda m: m["child"]["fields"].update(organization_id="caste"))
    assert "cannot be used" in attempt(lambda m: m["child"].update(sheet=m["submission"]["sheet"]))
    assert "only once" in attempt(lambda m: m["health_worker"].update(sheet="child", fields={}))
    attempt(lambda m: m.pop("child"))
    other = login("Super Administrator", "nepal")
    assert accept_suggestions(other, batch).status_code == 403
    # Kobo's own identifiers are always matched automatically, whatever is sent.
    assert accept_suggestions(admin, batch, lambda m: m["submission"]["fields"].pop("_uuid")).status_code == 202
    assert admin.get(f"/api/imports/{batch}").json()["field_mapping"]["submission"]["fields"]["_uuid"] == "_uuid"


def test_the_health_worker_sheet_is_optional(admin, upload):
    assert upload(admin, [submission()], change=lambda m: m.pop("health_worker"))["inserted_records"] == 1
    assert (count(Child), count(HealthWorker)) == (1, 0)


def test_an_unfinished_match_can_be_cancelled(admin, tmp_path):
    batch = send(admin, tmp_path, [submission()])
    assert admin.post(f"/api/imports/{batch}/cancel").status_code == 204
    assert not list(get_settings().uploads_dir.glob(f"{batch}*"))


def test_import_history_is_complete(admin, upload):
    batch = upload(admin, [submission()])["id"]
    item = admin.get("/api/imports").json()["items"][0]
    assert item["uploaded_by"] == admin.email and len(item["checksum"]) == 64
    assert item["status"] == "completed" and item["finished_at"]
    log = admin.get("/api/audit-logs", params={"action": "import"}).json()["items"]
    actions = {a["action"] for a in log if a["target_id"] == batch}
    assert actions == {"import.uploaded", "import.matched", "import.confirmed", "import.completed"}
    with system_session() as db:
        assert db.scalars(select(Submission.first_batch_id)).one() == db.scalars(select(ImportBatch.id)).one()


REAL = sorted(Path(__file__).parents[2].glob("National_Nutrition_Screening*.xlsx"))


@pytest.mark.skipif(not REAL, reason="the source workbook is not committed")
def test_the_real_export_is_understood(admin):
    book = parse(REAL[0])
    assert book.sheet_rows == {"submission": 1, "child": 1, "health_worker": 1}
    assert not book.records[0].errors and not book.issues
    assert book.records[0].children[0].values["quality_flags"] == ["zscore_implausible"]
    response = admin.post("/api/imports", files={"file": (REAL[0].name, REAL[0].read_bytes())})
    batch = response.json()["id"]
    assert accept_suggestions(admin, batch).status_code == 202
    body = {"mode": "upsert", "create_missing_organizations": True}
    assert admin.post(f"/api/imports/{batch}/confirm", json=body).status_code == 202
    assert admin.get(f"/api/imports/{batch}").json()["inserted_records"] == 1
