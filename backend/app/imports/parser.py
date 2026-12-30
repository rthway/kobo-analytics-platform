"""Read a KoboToolbox nutrition-screening workbook into plain typed records. No database access."""

import hashlib
import json
import math
import re
import uuid
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from app.common.bs import NEPAL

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
OPTIONAL_SHEETS = {"health_worker"}
LINK = "_submission__uuid"  # Kobo's own link from a repeat-group row to its submission
# Written by Kobo itself, never renamed, and what duplicate detection relies on: always matched automatically.
LOCKED = {"_id", "_uuid", "meta/rootUuid", "_submission_time"}
# Other spellings suggested as a match. A person confirms every match before anything is imported.
SIMILAR = {
    "program_date": ("date", "screening_date"),
    "palika": ("municipality", "local_level"),
    "ward": ("ward_number",),
    "child_sn": ("sn", "serial_number", "child_number"),
    "child_name": ("name_of_child",),
    "sex": ("gender",),
    "dob": ("date_of_birth", "birth_date"),
    "age_months": ("age", "age_in_months"),
    "oedema": ("edema",),
    "guardian_mobile": ("guardian_phone", "mobile"),
    "hw_name": ("health_worker_name",),
    "hw_post": ("health_worker_post", "post"),
    "hw_mobile": ("health_worker_mobile", "health_worker_phone"),
}
# Where a record belongs. These only make sense together.
LOCATION = ("province", "district", "palika", "ward")
# Identify a record, so they are never changed by an update of chosen columns.
KEYS = LOCKED | {"child_sn"}
# Health workers have no identifier, so single columns cannot be updated safely.
UPDATABLE = {"submission", "child"}
# The first row of this sheet marks a file made from our template: title, then the identifier of that copy.
TEMPLATE_SHEET, TEMPLATE_TITLE = "Instructions", "Nutrition screening import template"
TYPE_SAMPLE_ROWS = 100
# sheet kind -> {"sheet": sheet name, "fields": {field: column}, "update": [field] when only some may be updated}
Mapping = dict[str, dict[str, Any]]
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


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.rsplit("/", 1)[-1].lower())


def suggest(headers: list[str], kind: str, remembered: dict[str, str] | None = None) -> dict[str, str]:
    """Best guess for each field: the last confirmed match, else the same name, else a similar name."""
    result = _resolve(headers, SHEETS[kind])
    for name, header in (remembered or {}).items():
        if name in SHEETS[kind] and name not in LOCKED and header in headers:
            result = {k: v for k, v in result.items() if v != header} | {name: header}
    for name, (attribute, *_) in SHEETS[kind].items():
        if name in result or name in LOCKED:
            continue
        names = {_plain(n) for n in (name, attribute, *SIMILAR.get(name, ()))}
        matches = [h for h in headers if h and h not in result.values() and _plain(h) in names]
        if len(matches) == 1:
            result[name] = matches[0]
    return result


def _fits(headers: list[str], kind: str) -> bool:
    """Whether a sheet can hold this kind at all: repeat groups carry Kobo's link, the main sheet does not."""
    return LINK in headers if kind != "submission" else "_uuid" in headers and LINK not in headers


def _choose_sheets(headers: dict[str, list[str]]) -> dict[str, str]:
    """Pick the sheet with the most recognised columns for each kind."""
    result: dict[str, str] = {}
    for kind in SHEETS:
        scores = {
            name: len(suggest(columns, kind))
            for name, columns in headers.items()
            if name not in result.values() and _fits(columns, kind)
        }
        best = max(scores, key=lambda n: scores[n], default=None)
        # A health-worker group is optional, so an unrelated repeat group must not be taken for it.
        if best is not None and scores[best] > (0 if kind == "submission" else 1):
            result[kind] = best
    return result


def _missing(kind: str, fields: dict[str, str]) -> list[str]:
    return [name for name, spec in SHEETS[kind].items() if spec[2] and name not in fields]


def _headers(cells: Any) -> list[str]:
    return [str(h).strip() if h is not None else "" for h in cells]


def _looks_like(values: list[Any]) -> str:
    """What a column seems to hold. Only the type leaves this function, never a value."""
    filled = [v for v in values if v is not None and str(v).strip()]
    if not filled:
        return "empty"
    if all(isinstance(v, date) for v in filled):  # datetime is a date
        return "date"
    try:
        for value in filled:
            if isinstance(value, date | bool):
                return "text"
            Decimal(str(value).strip())
    except InvalidOperation:
        return "text"
    return "number"


def inspect(path: Path, remembered: Mapping | None = None) -> dict[str, Any]:
    """List the sheets and columns of a file with suggested matches, without reading all its rows."""
    book = _open(path)
    try:
        layout = []
        for sheet in book.worksheets:
            sheet.reset_dimensions()
            rows = sheet.iter_rows(values_only=True, max_row=TYPE_SAMPLE_ROWS + 1)
            headers = _headers(next(rows, ()))
            if not any(_fits(headers, kind) for kind in SHEETS):
                continue
            _check_unique(sheet.title, headers)
            sample = list(rows)
            layout.append(
                {
                    "name": sheet.title,
                    "columns": [
                        {"name": h, "type": _looks_like([r[i] for r in sample if i < len(r)])}
                        for i, h in enumerate(headers)
                        if h
                    ],
                    "suggested": {
                        kind: suggest(headers, kind, (remembered or {}).get(kind, {}).get("fields"))
                        for kind in SHEETS
                        if _fits(headers, kind)
                    },
                }
            )
    finally:
        book.close()
    if not any("submission" in s["suggested"] for s in layout) or not any("child" in s["suggested"] for s in layout):
        raise WorkbookError(NOT_THE_FORM)
    selected = _choose_sheets({s["name"]: [c["name"] for c in s["columns"]] for s in layout})
    main = next(s for s in layout if s["name"] == selected.get("submission"))
    absent = [f for f in _missing("submission", main["suggested"]["submission"]) if f in LOCKED]
    if absent:
        raise WorkbookError(f"The file is missing columns that KoboToolbox always adds: {', '.join(absent)}")
    return {"sheets": layout, "selected": selected}


def check_mapping(layout: dict[str, Any], mapping: Mapping) -> Mapping:
    """Validate a person's matches against the file. Returns them with Kobo's own columns filled in."""
    sheets = {s["name"]: s for s in layout["sheets"]}
    result: Mapping = {}
    for kind, known in SHEETS.items():
        chosen = mapping.get(kind)
        if chosen is None:
            if kind in OPTIONAL_SHEETS:
                continue
            raise WorkbookError(f"Choose the sheet for '{kind}'")
        sheet = sheets.get(chosen["sheet"])
        if sheet is None or kind not in sheet["suggested"]:
            raise WorkbookError(f"The sheet chosen for '{kind}' cannot be used for it")
        if sheet["name"] in (r["sheet"] for r in result.values()):
            raise WorkbookError("Each sheet can be used only once")
        headers = [c["name"] for c in sheet["columns"]]
        automatic = {k: v for k, v in _resolve(headers, known).items() if k in LOCKED}
        fields = {k: v for k, v in chosen["fields"].items() if k not in LOCKED} | automatic
        if not fields.keys() <= known.keys() or not set(fields.values()) <= set(headers):
            raise WorkbookError(f"The matches for '{kind}' contain an unknown field or column")
        if len(set(fields.values())) != len(fields):
            raise WorkbookError(f"A column of '{kind}' is matched to more than one field")
        if missing := _missing(kind, fields):
            raise WorkbookError(f"Match the required fields of '{kind}': {', '.join(missing)}")
        result[kind] = {"sheet": sheet["name"], "fields": fields}
    if any(m.get("update") is not None for m in mapping.values()):
        _check_update(mapping, result)
    return result


def _check_update(mapping: Mapping, result: Mapping) -> None:
    """Add the columns allowed to change stored records to the checked matches."""
    for kind, match in result.items():
        update = list(dict.fromkeys(mapping[kind].get("update") or []))
        if kind not in UPDATABLE:
            if update:
                raise WorkbookError("Single columns of health workers cannot be updated")
            continue
        if not set(update) <= match["fields"].keys() - KEYS:
            raise WorkbookError(f"A column chosen for updating in '{kind}' is not matched or identifies the record")
        match["update"] = update
    chosen = set(result["submission"]["update"])
    location = {f for f in LOCATION if f in result["submission"]["fields"]}
    if chosen & location and not location <= chosen:
        raise WorkbookError("Province, district, palika and ward can only be updated together")
    if not chosen and not result["child"]["update"]:
        raise WorkbookError("Choose at least one column to update")


def chosen_updates(mapping: Mapping | None) -> dict[str, list[str]] | None:
    """The fields allowed to change stored records, or None when all of them are."""
    if not mapping or not any("update" in m for m in mapping.values()):
        return None
    return {kind: mapping.get(kind, {}).get("update", []) for kind in UPDATABLE}


def _check_unique(title: str, headers: list[str]) -> None:
    named = [h for h in headers if h]
    if len(named) != len(set(named)):
        raise WorkbookError(f"The sheet '{title}' has repeated column names")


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


def _hash(record: Record, rematched: dict[str, dict[str, str | None]]) -> str:
    def stable(raw: dict) -> dict:
        return {k: v for k, v in raw.items() if k not in VOLATILE}

    content = [
        stable(record.row.raw),
        sorted((stable(c.raw) for c in record.children), key=lambda r: json.dumps(r, sort_keys=True)),
        [stable(w.raw) for w in record.workers],
    ]
    if rematched:  # the same cells stored in different fields are a different record
        content.append(rematched)
    return hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


NOT_THE_FORM = (
    "This does not look like the nutrition screening form. Export it from KoboToolbox as XLS "
    "with all versions and 'XML values and headers'."
)


def _open(path: Path) -> Any:
    try:
        return load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises many types for damaged files
        raise WorkbookError("The workbook is damaged and cannot be read") from exc


def parse(path: Path, mapping: Mapping | None = None) -> Workbook:
    """Read every row using confirmed matches, or the suggested ones when none are given."""
    if mapping is None:
        layout = inspect(path)
        sheets = {s["name"]: s for s in layout["sheets"]}
        suggested = {
            kind: {"sheet": name, "fields": sheets[name]["suggested"][kind]}
            for kind, name in layout["selected"].items()
        }
        mapping = check_mapping(layout, suggested)
    book = _open(path)
    try:
        return _parse(book, mapping)
    finally:
        book.close()


def _template_id(book: Any) -> uuid.UUID | None:
    if TEMPLATE_SHEET not in book.sheetnames:
        return None
    first: tuple[Any, ...] = next(book[TEMPLATE_SHEET].iter_rows(values_only=True, max_row=1), ())
    if len(first) < 2 or first[0] != TEMPLATE_TITLE:
        return None
    try:
        return uuid.UUID(str(first[1]).strip())
    except ValueError:
        return None


def _index(value: Any) -> str:
    """Row numbers as typed by people: 1, 1.0 and "1" are the same."""
    return str(int(value) if isinstance(value, float) and value.is_integer() else value or "").strip()


def _complete(raw: dict, template: uuid.UUID, program_date: str | None) -> None:
    """Fill in what Kobo would have added. The same row of the same copy always gets the same identifier."""
    if _index(raw.get("_uuid")) == "" and (number := _index(raw.get("_index"))):
        raw["_uuid"] = str(uuid.uuid5(template, number))
    if raw.get("_submission_time") in (None, ""):
        raw["_submission_time"] = raw.get(program_date or "")


TEMPLATE_HINTS = {
    "_uuid": ("_index", "'_index' is required but empty"),
    "_submission_time": ("program_date", "'program_date' is required but empty"),
}


def _parse(book: Any, matches: Mapping) -> Workbook:
    template = _template_id(book)
    rows: dict[str, list[tuple[Row, list[Issue]]]] = {}
    parent_key: dict[tuple[str, int], tuple[str, str]] = {}
    columns: dict[str, dict[str, str | None]] = {}
    rematched: dict[str, dict[str, str | None]] = {}
    for kind, match in matches.items():
        sheet = book[match["sheet"]]
        sheet.reset_dimensions()
        iterator = sheet.iter_rows(values_only=True)
        headers = _headers(next(iterator, ()))
        _check_unique(sheet.title, headers)
        named = [h for h in headers if h]
        mapping = match["fields"]
        usual = _resolve(headers, SHEETS[kind])
        if changed := {f: mapping.get(f) for f in SHEETS[kind] if mapping.get(f) != usual.get(f)}:
            rematched[kind] = changed
        by_header = {h: SHEETS[kind][s][0] for s, h in mapping.items()}
        columns[kind] = {h: by_header.get(h) for h in named}
        rows[kind] = []
        for number, cells in enumerate(iterator, start=2):
            if all(c is None or c == "" for c in cells):
                continue
            raw = {h: c for h, c in zip(headers, cells, strict=False) if h}
            if template and kind == "submission":
                _complete(raw, template, mapping.get("program_date"))
            row, found = _read_row(number, raw, mapping, kind)
            if template:
                for i in found:
                    if i.code == "missing_value" and i.field in TEMPLATE_HINTS:
                        i.field, i.message = TEMPLATE_HINTS[i.field]
            rows[kind].append((row, found))
            if kind != "submission":
                uid = str(raw.get(LINK) or "").strip().removeprefix("uuid:")
                parent_key[kind, number] = uid, _index(raw.get("_parent_index"))

    records: list[Record] = []
    issues: list[Issue] = []
    by_uuid: dict[str, list[Record]] = defaultdict(list)
    by_index: dict[str, list[Record]] = defaultdict(list)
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
        by_index[_index(row.raw.get("_index"))].append(record)
        if kobo:
            by_uuid[str(kobo)].append(record)

    for kind in ("child", "health_worker"):
        for row, row_issues in rows.get(kind, []):
            uid, index = parent_key[kind, row.number]
            # People filling in the template link rows by number only.
            parents = by_index.get(index) if template and index and not uid else by_uuid.get(uid)
            if not parents:
                issues.append(
                    Issue(
                        kind, row.number, "_submission__uuid", "error", "orphan", "No matching submission in the file"
                    )
                )
                continue
            # _parent_index only matters when a submission appears twice in one file.
            parent = next((p for p in parents if _index(p.row.raw.get("_index")) == index), parents[0])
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
        record.content_hash = _hash(record, rematched)

    exported = book.properties.created
    if template:  # unlike an export, a template is edited: what counts is when it was last saved
        exported = max(filter(None, (exported, book.properties.modified)), default=None)
    if exported and exported.tzinfo is None:
        exported = exported.replace(tzinfo=UTC)
    if template and exported:
        exported = min(exported, datetime.now(UTC))
    return Workbook(exported, records, issues, columns, {k: len(v) for k, v in rows.items()})
