"""Read a KoboToolbox nutrition-screening workbook into plain typed records. No database access."""

import hashlib
import json
import math
import re
import uuid
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

NEPAL = timezone(timedelta(hours=5, minutes=45))
WHZ_LIMIT = 5  # WHO flags weight-for-height z-scores beyond +/-5 as implausible

# source column -> (model attribute, type, required, sensitive)
SUBMISSION_FIELDS: dict[str, tuple[str, str, bool, bool]] = {
    "start": ("started_at", "local_datetime", False, False),
    "end": ("ended_at", "local_datetime", False, False),
    "consent": ("consent", "code", False, False),
    "program_date": ("program_date", "date", False, False),
    "province": ("province_code", "code", True, False),
    "district": ("district_code", "code", True, False),
    "palika": ("palika_code", "code", True, False),
    "ward": ("ward_no", "int", False, False),
    "place": ("place", "text", False, True),
    "_gps_latitude": ("gps_latitude", "number", False, True),
    "_gps_longitude": ("gps_longitude", "number", False, True),
    "_gps_altitude": ("gps_altitude", "number", False, True),
    "_gps_precision": ("gps_precision", "number", False, False),
    "_id": ("kobo_id", "int", False, False),
    "_uuid": ("kobo_uuid", "uuid", True, False),
    "meta/rootUuid": ("root_uuid", "uuid", False, False),
    "_submission_time": ("submission_time", "utc_datetime", True, False),
    "_validation_status": ("validation_status", "code", False, False),
    "_status": ("kobo_status", "code", False, False),
    "_submitted_by": ("submitted_by", "text", False, True),
    "__version__": ("form_version", "code", False, False),
}
CHILD_FIELDS: dict[str, tuple[str, str, bool, bool]] = {
    "child_sn": ("child_sn", "code", True, False),
    "child_name": ("child_name", "text", False, True),
    "caste": ("caste", "code", False, False),
    "disability": ("disability", "code", False, False),
    "sex": ("sex", "code", False, False),
    "dob": ("dob", "date", False, True),
    "age_months": ("age_months", "int", False, False),
    "measured_before": ("measured_before", "code", False, False),
    "previous_status": ("previous_status", "code", False, False),
    "muac": ("muac_mm", "number", False, False),
    "muac_status": ("muac_status", "code", False, False),
    "method": ("method", "code", False, False),
    "height": ("height_cm", "number", False, False),
    "height_corrected": ("height_corrected_cm", "number", False, False),
    "weight": ("weight_kg", "number", False, False),
    "zscore": ("zscore", "number", False, False),
    "wfh_status": ("wfh_status", "code", False, False),
    "oedema": ("oedema", "code", False, False),
    "final_status": ("final_status", "code", False, False),
    "guardian_mobile": ("guardian_mobile", "text", False, True),
}
WORKER_FIELDS: dict[str, tuple[str, str, bool, bool]] = {
    "hw_name": ("hw_name", "text", False, True),
    "hw_post": ("hw_post", "code", False, False),
    "hw_mobile": ("hw_mobile", "text", False, True),
}
SHEETS = {"submission": SUBMISSION_FIELDS, "child": CHILD_FIELDS, "health_worker": WORKER_FIELDS}
# Export bookkeeping: changes between exports without the submission changing.
VOLATILE = {"_index", "_parent_index", "_parent_table_name"}
MAX_LENGTH = {"code": 50, "text": 500}
# Exclusive bounds that keep values inside their database columns.
NUMBER_LIMIT = {"gps_latitude": 90.0001, "gps_longitude": 180.0001, "gps_altitude": 10_000, "gps_precision": 1e7}
INT_LIMIT = {"kobo_id": 2**63, "ward_no": 100, "age_months": 1500}


class WorkbookError(ValueError):
    """The file as a whole cannot be imported. The message is shown to the administrator."""


@dataclass
class Issue:
    sheet: str
    row_number: int
    field: str | None
    severity: str
    code: str
    message: str


@dataclass
class Row:
    number: int
    values: dict[str, Any]
    raw: dict[str, Any]


@dataclass
class Record:
    row: Row
    root_uuid: uuid.UUID | None = None
    children: list[Row] = field(default_factory=list)
    workers: list[Row] = field(default_factory=list)
    errors: list[Issue] = field(default_factory=list)
    content_hash: str = ""


@dataclass
class Workbook:
    exported_at: datetime | None
    records: list[Record]
    issues: list[Issue]
    columns: dict[str, dict[str, str | None]]  # sheet kind -> {column: mapped attribute}
    sheet_rows: dict[str, int]


def check_file(path: Path, max_uncompressed: int) -> None:
    """Reject anything that is not a plain, macro-free, reasonably sized .xlsx."""
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            names = {i.filename for i in infos}
            if not {"[Content_Types].xml", "xl/workbook.xml"} <= names:
                raise WorkbookError("This is not an Excel .xlsx workbook")
            if any(n.lower().endswith("vbaproject.bin") for n in names):
                raise WorkbookError("Workbooks containing macros are not accepted")
            if len(infos) > 2000 or sum(i.file_size for i in infos) > max_uncompressed:
                raise WorkbookError("The workbook is too large once unpacked")
    except zipfile.BadZipFile:
        raise WorkbookError("This is not an Excel .xlsx workbook") from None


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if value is None or isinstance(value, str | int | float | bool):
        return value
    return str(value)


def _datetime(value: Any, assumed: timezone) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.strip())
    if not isinstance(value, datetime):
        raise ValueError
    return value if value.tzinfo else value.replace(tzinfo=assumed)


def convert(value: Any, kind: str, name: str) -> Any:
    """Convert one cell. Raises ValueError when it does not fit the expected type."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if kind in ("code", "text"):
        if isinstance(value, float) and value.is_integer():
            value = int(value)  # Excel turns "1" and phone numbers into floats
        result = str(value).strip()
        if len(result) > MAX_LENGTH[kind]:
            raise ValueError
        return result
    if kind == "uuid":
        return uuid.UUID(str(value).strip().removeprefix("uuid:"))
    if kind == "local_datetime":
        return _datetime(value, NEPAL)
    if kind == "utc_datetime":
        return _datetime(value, UTC)
    if kind == "date":
        if isinstance(value, datetime):
            return value.date()
        return value if isinstance(value, date) else date.fromisoformat(str(value).strip()[:10])
    if isinstance(value, bool):
        raise ValueError
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        raise ValueError from None
    if not number.is_finite():
        raise ValueError
    if kind == "int":
        if number != number.to_integral_value() or not 0 <= number < INT_LIMIT.get(name, 2**31):
            raise ValueError
        return int(number)
    if abs(number) >= NUMBER_LIMIT.get(name, 10_000):
        raise ValueError
    return number


def _resolve(headers: list[str], fields: dict[str, tuple[str, str, bool, bool]]) -> dict[str, str]:
    """Map expected names to headers, allowing Kobo's optional 'group/question' prefixes."""
    result = {}
    for name in fields:
        if name in headers:
            result[name] = name
        else:
            matches = [h for h in headers if h.endswith("/" + name)]
            if len(matches) == 1:
                result[name] = matches[0]
    return result


def _kind(headers: list[str]) -> str | None:
    has = {h.rsplit("/", 1)[-1] for h in headers}
    if "_submission__uuid" in headers:
        return "child" if "child_sn" in has else "health_worker" if "hw_name" in has else None
    return "submission" if {"_uuid", "province", "palika"} <= has else None


def _read_row(number: int, raw: dict, mapping: dict, kind: str) -> tuple[Row, list[Issue]]:
    values: dict[str, Any] = {}
    issues = []
    for source, (attribute, type_, required, _) in SHEETS[kind].items():
        cell = raw.get(mapping.get(source, ""))
        try:
            values[attribute] = convert(cell, type_, attribute)
        except (ValueError, OverflowError):
            values[attribute] = None
            # The message never quotes the value: it may be personal data.
            severity = "error" if required else "warning"
            suffix = "" if required else "; stored empty, original kept"
            issues.append(
                Issue(kind, number, source, severity, "invalid_value", f"'{source}' is not a valid value{suffix}")
            )
            continue
        if required and values[attribute] is None:
            issues.append(Issue(kind, number, source, "error", "missing_value", f"'{source}' is required but empty"))
    clean = {k: _jsonable(v) for k, v in raw.items() if v is not None and v != ""}
    return Row(number, values, clean), issues


def quality_flags(child: dict[str, Any], program_date: date | None) -> list[str]:
    """Point out suspicious values. Source values are never corrected."""
    flags = []
    z, age, muac, dob = child["zscore"], child["age_months"], child["muac_mm"], child["dob"]
    if z is not None and abs(z) > WHZ_LIMIT:
        flags.append("zscore_implausible")
    if z is not None and z < -2 and child["wfh_status"] == "normal":
        flags.append("status_contradicts_zscore")
    if age is not None and age > 59:
        flags.append("age_over_59_months")
    if dob and program_date:
        months = (program_date.year - dob.year) * 12 + program_date.month - dob.month - (program_date.day < dob.day)
        if months < 0 or (age is not None and abs(months - age) > 1):
            flags.append("age_contradicts_dob")
    if muac is not None and not 60 <= muac <= 250:
        flags.append("muac_implausible")
    if muac is None and z is None:
        flags.append("no_measurement")
    return flags


def _hash(record: Record) -> str:
    def stable(raw: dict) -> dict:
        return {k: v for k, v in raw.items() if k not in VOLATILE}

    content = [
        stable(record.row.raw),
        sorted((stable(c.raw) for c in record.children), key=lambda r: json.dumps(r, sort_keys=True)),
        [stable(w.raw) for w in record.workers],
    ]
    return hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def parse(path: Path) -> Workbook:
    try:
        book = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises many types for damaged files
        raise WorkbookError("The workbook is damaged and cannot be read") from exc
    try:
        return _parse(book)
    finally:
        book.close()


def _parse(book: Any) -> Workbook:
    rows: dict[str, list[tuple[Row, list[Issue]]]] = {}
    parent_key: dict[tuple[str, int], tuple[str, str]] = {}
    columns: dict[str, dict[str, str | None]] = {}
    for sheet in book.worksheets:
        sheet.reset_dimensions()
        iterator = sheet.iter_rows(values_only=True)
        headers = [str(h).strip() if h is not None else "" for h in next(iterator, ())]
        kind = _kind(headers)
        if kind is None:
            continue
        if kind in rows:
            raise WorkbookError(f"The workbook has more than one '{kind}' sheet")
        named = [h for h in headers if h]
        if len(named) != len(set(named)):
            raise WorkbookError(f"The '{kind}' sheet has repeated column names")
        mapping = _resolve(headers, SHEETS[kind])
        missing = [s for s, spec in SHEETS[kind].items() if spec[2] and s not in mapping]
        if missing:
            raise WorkbookError(f"The '{kind}' sheet is missing required columns: {', '.join(missing)}")
        by_header = {h: SHEETS[kind][s][0] for s, h in mapping.items()}
        columns[kind] = {h: by_header.get(h) for h in named}
        rows[kind] = []
        for number, cells in enumerate(iterator, start=2):
            if all(c is None or c == "" for c in cells):
                continue
            raw = {h: c for h, c in zip(headers, cells, strict=False) if h}
            rows[kind].append(_read_row(number, raw, mapping, kind))
            if kind != "submission":
                uid = str(raw.get("_submission__uuid") or "").strip().removeprefix("uuid:")
                parent_key[kind, number] = uid, str(raw.get("_parent_index"))

    if "submission" not in rows or "child" not in rows:
        raise WorkbookError(
            "This does not look like the nutrition screening form. Export it from KoboToolbox as XLS "
            "with all versions and 'XML values and headers'."
        )

    records: list[Record] = []
    issues: list[Issue] = []
    by_uuid: dict[str, list[Record]] = defaultdict(list)
    seen: dict[uuid.UUID, int] = {}
    seen_kobo: dict[uuid.UUID, int] = {}
    for row, row_issues in rows["submission"]:
        issues += [i for i in row_issues if i.severity != "error"]
        record = Record(row, errors=[i for i in row_issues if i.severity == "error"])
        # Forms predating rootUuid have only _uuid; for an unedited submission they are equal.
        root = row.values["root_uuid"] or row.values["kobo_uuid"]
        record.root_uuid = row.values["root_uuid"] = root
        kobo = row.values["kobo_uuid"]
        first = seen.get(root) or seen_kobo.get(kobo) if root and kobo else None
        if first:
            record.errors.append(
                Issue(
                    "submission", row.number, "_uuid", "error", "duplicate_in_file", f"Same submission as row {first}"
                )
            )
        elif root and kobo:
            seen[root] = seen_kobo[kobo] = row.number
        for code in ("province_code", "district_code", "palika_code"):
            value = row.values[code]
            if value and re.search(r"[^\x00-\x7f]", value):
                record.errors.append(
                    Issue(
                        "submission",
                        row.number,
                        code.removesuffix("_code"),
                        "error",
                        "label_not_code",
                        "Contains a translated label. Re-export with 'XML values and headers'.",
                    )
                )
        records.append(record)
        if kobo:
            by_uuid[str(kobo)].append(record)

    for kind in ("child", "health_worker"):
        for row, row_issues in rows.get(kind, []):
            uid, index = parent_key[kind, row.number]
            parents = by_uuid.get(uid)
            if not parents:
                issues.append(
                    Issue(
                        kind, row.number, "_submission__uuid", "error", "orphan", "No matching submission in the file"
                    )
                )
                continue
            # _parent_index only matters when a submission appears twice in one file.
            parent = next((p for p in parents if str(p.row.raw.get("_index")) == index), parents[0])
            (parent.children if kind == "child" else parent.workers).append(row)
            parent.errors += [i for i in row_issues if i.severity == "error"]
            issues += [i for i in row_issues if i.severity != "error"]

    for record in records:
        serials: set[str] = set()
        for child in record.children:
            sn = child.values["child_sn"]
            if sn in serials:
                record.errors.append(
                    Issue(
                        "child",
                        child.number,
                        "child_sn",
                        "error",
                        "duplicate_child",
                        "child_sn repeats in a submission",
                    )
                )
            serials.add(sn)
            child.values["quality_flags"] = quality_flags(child.values, record.row.values["program_date"])
        record.content_hash = _hash(record)

    exported = book.properties.created
    if exported and exported.tzinfo is None:
        exported = exported.replace(tzinfo=UTC)
    return Workbook(exported, records, issues, columns, {k: len(v) for k, v in rows.items()})
