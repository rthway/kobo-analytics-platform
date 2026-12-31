"""Updating only chosen columns of stored records, and the Excel template."""

import io
import time
from datetime import datetime

import pytest
from openpyxl import load_workbook
from sqlalchemy import func, select

from app.common.db import system_session
from app.models import Child, HealthWorker, Organization, Submission, SubmissionRevision
from tests.conftest import accept_suggestions
from tests.workbook import BHIMESHWOR, KALINCHOWK, child, edited, submission

PARSA = ("madhesh", "parsa", "parsa_bahudarmai_m")
LOCATION = ["province", "district", "palika", "ward"]


@pytest.fixture
def admin(login):
    return login("Super Administrator", "nepal")


def only(*child_fields, submission=()):
    def change(mapping):
        mapping["child"]["update"] = list(child_fields)
        mapping["submission"]["update"] = list(submission)

    return change


def one(model):
    with system_session() as db:
        return db.scalars(select(model)).one()


def count(model):
    with system_session() as db:
        return db.scalar(select(func.count()).select_from(model))


def test_only_the_chosen_column_changes(admin, upload):
    original = submission()
    upload(admin, [original])
    changed = edited(original, weight=11, height=99, child_name="Synthetic Other")
    changed["main"]["consent"] = "no"
    changed["workers"][0]["hw_post"] = "anm"
    result = upload(admin, [changed], days_later=1, change=only("weight"))
    assert (result["updated_records"], result["inserted_records"]) == (1, 0)
    c, s, w = one(Child), one(Submission), one(HealthWorker)
    assert (float(c.weight_kg), float(c.height_cm), c.child_name) == (11, 75, "Synthetic Child 1")
    assert (c.raw["weight"], c.raw["height"]) == (11, 75)
    assert (s.consent, str(s.kobo_uuid), w.hw_post) == ("yes", original["main"]["_uuid"], "fchv")
    assert float(one(SubmissionRevision).snapshot["children"][0]["weight_kg"]) == 9
    # A later full import still brings in everything else.
    assert upload(admin, [changed], days_later=2)["updated_records"] == 1
    c = one(Child)
    assert (float(c.height_cm), c.child_name, one(HealthWorker).hw_post) == (99, "Synthetic Other", "anm")


def test_going_back_to_the_first_values_is_not_mistaken_for_no_change(admin, upload):
    s = submission()
    upload(admin, [s])
    upload(admin, [edited(s, weight=11)], days_later=1, change=only("weight"))
    assert upload(admin, [s], days_later=2)["updated_records"] == 1
    assert float(one(Child).weight_kg) == 9


def test_other_differences_are_ignored_and_older_files_refused(admin, upload):
    s = submission()
    upload(admin, [s], days_later=5)
    other = edited(s, height=99, weight="9.001")  # stored with two decimals: not a change
    assert upload(admin, [other], days_later=6, change=only("weight"))["skipped_records"] == 1
    result = upload(admin, [edited(s, weight=11)], days_later=1, change=only("weight"))
    assert (result["updated_records"], result["issues"][0]["code"]) == (0, "not_newer")
    assert count(SubmissionRevision) == 0


def test_empty_and_unreadable_cells_keep_the_stored_value(admin, upload):
    s = submission(children=[child("1"), child("2")])
    upload(admin, [s])
    changed = edited(s, weight=None, height=80)
    changed["children"][1]["weight"] = "heavy"
    assert upload(admin, [changed], days_later=1, change=only("weight", "height"))["updated_records"] == 1
    with system_session() as db:
        rows = {c.child_sn: (float(c.weight_kg), float(c.height_cm)) for c in db.scalars(select(Child))}
    assert rows == {"1": (9, 80), "2": (9, 75)}


def test_children_are_neither_added_nor_removed(admin, upload):
    s = submission(children=[child("1"), child("2")])
    upload(admin, [s])
    changed = edited(s, weight=11)
    changed["children"][1]["child_sn"] = "3"
    result = upload(admin, [changed], days_later=1, change=only("weight"))
    assert "child_not_stored" in {i["code"] for i in result["issues"]}
    with system_session() as db:
        assert {c.child_sn: float(c.weight_kg) for c in db.scalars(select(Child))} == {"1": 11, "2": 9}


def test_quality_flags_follow_the_new_values(admin, upload):
    s = submission()
    upload(admin, [s])
    upload(admin, [edited(s, zscore="10.1")], days_later=1, change=only("zscore"))
    assert one(Child).quality_flags == ["zscore_implausible"]
    late = edited(s)
    late["main"]["program_date"] = datetime(2028, 1, 5)
    upload(admin, [late], days_later=2, change=only(submission=["program_date"]))
    assert one(Child).quality_flags == ["zscore_implausible", "age_contradicts_dob"]


def test_location_moves_the_record_only_when_chosen(admin, upload, orgs):
    s = submission()
    upload(admin, [s])
    moved = edited(s, weight=11)
    moved["main"] |= dict(zip(LOCATION[:3], KALINCHOWK, strict=True))
    upload(admin, [moved], days_later=1, change=only("weight"))
    assert (one(Submission).palika_code, one(Child).organization_id) == (BHIMESHWOR[2], one(Submission).organization_id)
    upload(admin, [moved], days_later=2, change=only(submission=LOCATION))
    with system_session() as db:
        s, c = db.scalars(select(Submission)).one(), db.scalars(select(Child)).one()
        assert orgs["dolakha_kalinchowk_m"] in db.get(Organization, s.organization_id).path
        assert (s.palika_code, c.organization_id) == (KALINCHOWK[2], s.organization_id)


def test_records_of_other_areas_stay_out_of_reach(admin, login, upload, other_province):
    s, own = submission(PARSA), submission()
    upload(admin, [s, own])
    stolen = edited(s, weight=11)
    stolen["main"] |= dict(zip(LOCATION[:3], BHIMESHWOR, strict=True))
    district = login("National Administrator", "dolakha")
    result = upload(district, [stolen], days_later=1, change=only("weight"))
    assert (result["updated_records"], result["issues"][0]["code"]) == (0, "outside_scope")
    away = edited(own)
    away["main"] |= dict(zip(LOCATION[:3], PARSA, strict=True))
    result = upload(district, [away], days_later=1, change=only(submission=LOCATION))
    assert (result["updated_records"], result["issues"][0]["code"]) == (0, "outside_scope")


def test_new_records_are_added_unless_only_updating(admin, upload):
    s = submission()
    upload(admin, [s])
    rows = [edited(s, weight=11), submission()]
    result = upload(admin, rows, days_later=1, mode="update_only", change=only("weight"))
    assert (result["inserted_records"], result["updated_records"], result["skipped_records"]) == (0, 1, 1)
    assert upload(admin, rows, days_later=2, change=only("weight"))["inserted_records"] == 1
    assert upload(admin, [submission(PARSA)], mode="update_only", create=True)["inserted_records"] == 0
    with system_session() as db:
        assert db.scalar(select(func.count()).where(Organization.code == "madhesh")) == 0


def test_invalid_choices_are_refused(admin, upload):
    batch = upload(admin, [submission()], confirm=False)["id"]

    def attempt(change):
        response = accept_suggestions(admin, batch, change)
        assert response.status_code == 422, response.text
        return str(response.json()["detail"])

    assert "at least one" in attempt(only())
    assert "together" in attempt(only(submission=["palika"]))
    assert "identifies" in attempt(only("child_sn"))
    assert "identifies" in attempt(only(submission=["_uuid"]))
    assert "not matched" in attempt(only("organization_id"))
    assert "health workers" in attempt(lambda m: m["health_worker"].update(update=["hw_post"]))


def template(client):
    response = client.get("/api/imports/template.xlsx")
    assert response.status_code == 200
    return load_workbook(io.BytesIO(response.content))


def fill(book, sheet, **values):
    headers = [c.value for c in book[sheet][1]]
    assert values.keys() <= set(headers)
    book[sheet].append([values.get(h) for h in headers])


def send(client, book):
    out = io.BytesIO()
    book.save(out)
    return client.post("/api/imports", files={"file": ("template.xlsx", out.getvalue())}).json()["id"]


def finish(client, book, change=None):
    batch = send(client, book)
    response = accept_suggestions(client, batch, change)
    assert response.status_code == 202, response.text
    assert client.post(f"/api/imports/{batch}/confirm", json={"mode": "upsert"}).status_code == 202
    return client.get(f"/api/imports/{batch}").json()


def filled(client):
    book = template(client)
    place = dict(zip(LOCATION[:3], BHIMESHWOR, strict=True))
    for n in (1, 2):
        fill(book, "submission", _index=n, program_date=datetime(2026, 1, 5), ward=1, **place)
        fill(book, "child", _parent_index=n, child_sn=1, sex="female", weight=9, height=75)
    fill(book, "health_worker", _parent_index=2, hw_name="Synthetic Worker")
    return book


def test_a_filled_template_is_imported_and_can_be_corrected(admin):
    book = filled(admin)
    result = finish(admin, book)
    assert (result["inserted_records"], result["failed_records"], result["issue_count"]) == (2, 0, 0)
    assert (count(Submission), count(Child), count(HealthWorker)) == (2, 2, 1)
    # The same copy, corrected and saved again, updates its own rows.
    headers = [c.value for c in book["child"][1]]
    book["child"].cell(2, headers.index("weight") + 1).value = 12
    time.sleep(1.1)  # Excel files record the time of saving in whole seconds
    result = finish(admin, book)
    assert (result["inserted_records"], result["updated_records"], result["skipped_records"]) == (0, 1, 1)
    # Another copy with the same row numbers holds different submissions.
    assert finish(admin, filled(admin))["inserted_records"] == 2


def test_a_template_with_one_column_corrects_a_kobo_record(admin, upload):
    s = edited(submission())  # _uuid differs from rootUuid, as after an edit in Kobo
    upload(admin, [s])
    book = template(admin)
    root = s["main"]["meta/rootUuid"].removeprefix("uuid:")
    fill(book, "submission", _index=1, _uuid=root)  # what Data Explorer shows
    fill(book, "child", _parent_index=1, child_sn="1", weight=12)
    result = finish(admin, book, only("weight"))
    assert (result["updated_records"], result["failed_records"], result["issue_count"]) == (1, 0, 0)
    stored, c = one(Submission), one(Child)
    assert (str(stored.root_uuid), str(stored.kobo_uuid)) == (root, s["main"]["_uuid"])
    assert (float(c.weight_kg), float(c.height_cm), stored.palika_code) == (12, 75, BHIMESHWOR[2])


def test_a_full_update_from_the_template_keeps_both_identifiers(admin, upload):
    s = edited(submission())
    upload(admin, [s])
    book = template(admin)
    place = dict(zip(LOCATION[:3], BHIMESHWOR, strict=True))
    fill(book, "submission", _index=1, _uuid=s["main"]["_uuid"], program_date=datetime(2026, 1, 5), **place)
    assert finish(admin, book)["updated_records"] == 1
    stored = one(Submission)
    assert (str(stored.root_uuid), str(stored.kobo_uuid)) == (
        s["main"]["meta/rootUuid"].removeprefix("uuid:"),
        s["main"]["_uuid"],
    )


def test_mistakes_in_a_template_are_explained(admin):
    book = template(admin)
    place = dict(zip(LOCATION[:3], BHIMESHWOR, strict=True))
    fill(book, "submission", program_date=datetime(2026, 1, 5), **place)
    fill(book, "submission", _index=2, **place)
    fill(book, "child", _parent_index=9, child_sn=1)
    result = finish(admin, book)
    assert (result["inserted_records"], result["failed_records"]) == (0, 2)
    assert {(i["field"], i["code"]) for i in result["issues"]} == {
        ("_index", "missing_value"),
        ("program_date", "missing_value"),
        ("_submission__uuid", "orphan"),
    }


def test_the_template_lists_only_areas_of_the_importer(login, other_province):
    def codes(client):
        return {row[2].value for row in template(client)["Area codes"].iter_rows(min_row=2)}

    assert codes(login("National Administrator", "dolakha")) == {BHIMESHWOR[2], KALINCHOWK[2]}
    assert PARSA[2] in codes(login("Super Administrator", "nepal"))
    assert login("District Administrator", "dolakha").get("/api/imports/template.xlsx").status_code == 403
