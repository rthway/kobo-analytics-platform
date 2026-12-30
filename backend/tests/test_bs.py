import csv
import io
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from app.common.bs import to_bs
from tests.workbook import submission

ROOT = Path(__file__).parents[2]


@pytest.mark.parametrize(
    ("gregorian", "bs"),
    [
        (date(1943, 4, 14), "2000-01-01"),
        (date(2015, 4, 25), "2072-01-12"),  # Gorkha earthquake
        (date(2015, 9, 20), "2072-06-03"),  # Constitution Day
        (date(2023, 4, 13), "2079-12-30"),
        (date(2023, 4, 14), "2080-01-01"),  # New Year
        (date(2026, 12, 30), "2083-09-15"),
        (datetime(2026, 12, 29, 18, 14, tzinfo=UTC), "2083-09-14"),
        (datetime(2026, 12, 29, 18, 15, tzinfo=UTC), "2083-09-15"),  # midnight in Nepal
        (date(1943, 4, 13), None),
        (date(2100, 1, 1), None),
    ],
)
def test_known_dates(gregorian, bs):
    assert to_bs(gregorian) == bs


def test_the_website_uses_the_same_calendar():
    website = ROOT / "frontend/src/lib/bs-calendar.json"
    assert website.read_text() == (ROOT / "backend/app/common/bs_calendar.json").read_text()


def export(client, columns):
    job = client.post("/api/exports", json={"entity": "children", "file_format": "csv", "columns": columns}).json()[
        "id"
    ]
    response = client.get(f"/api/exports/{job}/download")
    return response, list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))


def test_downloads_give_every_date_in_bs_too(login, upload):
    admin = login("Super Administrator", "nepal")
    upload(admin, [submission(program_date=None), submission()])
    response, rows = export(admin, ["program_date", "sex", "dob", "submission_time"])
    assert list(rows[0]) == [
        "Program date", "Program date (BS)", "Sex", "Date of birth", "Date of birth (BS)",
        "Submitted at (UTC)", "Submitted at (BS)",
    ]  # fmt: skip
    assert (rows[0]["Program date"], rows[0]["Program date (BS)"]) == ("2026-01-05", "2082-09-21")
    assert (rows[0]["Date of birth"], rows[0]["Date of birth (BS)"]) == ("2025-01-01", "2081-09-17")
    assert rows[0]["Submitted at (BS)"] == "2082-09-21"
    assert rows[1]["Program date (BS)"] == ""
    assert "-BS.csv" in response.headers["content-disposition"]


def test_a_hidden_birth_date_is_hidden_in_bs_too(login, upload):
    upload(login("Super Administrator", "nepal"), [submission()])
    _, rows = export(login("Data Analyst", "nepal"), ["dob"])
    assert rows == [{"Date of birth": "***", "Date of birth (BS)": "***"}]
