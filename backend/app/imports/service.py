"""Decide what an import would do (plan) and do it (apply). Both use the same classification."""

import hashlib
import uuid
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import Row as SqlRow
from sqlalchemy import delete, func, insert, literal, select, text, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.imports.parser import LOCATION, SHEETS, Issue, Mapping, Record, Row, Workbook, chosen_updates, quality_flags
from app.models import (
    Child,
    Dataset,
    DatasetField,
    HealthWorker,
    ImportBatch,
    ImportError_,
    Organization,
    Submission,
    SubmissionRevision,
)
from app.organizations import service as organizations

CHUNK = 1000
MAX_STORED_ISSUES = 20_000
SAMPLE_ROWS = 20
LEVELS = (("province", "province_code"), ("district", "district_code"), ("municipality", "palika_code"))


@dataclass
class Planned:
    action: str  # new | update | unchanged | conflict | invalid | unmapped
    record: Record
    organization_id: uuid.UUID | None = None
    existing: SqlRow | None = None
    # Only when chosen columns are updated: what differs from the stored record, and its original cells.
    values: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)
    children: list[tuple[uuid.UUID, dict[str, Any], dict[str, Any]]] = field(default_factory=list)


def chunks[T](items: Sequence[T], size: int = CHUNK) -> Iterator[Sequence[T]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


class Geography:
    """Match province/district/palika/ward codes to organisations, optionally creating missing ones."""

    def __init__(self, db: Session, scope: Iterable[uuid.UUID], create: bool = False) -> None:
        self.db, self.scope, self.create = db, set(scope), create
        self.index = organizations.by_code(db)
        self.root = db.scalar(
            select(Organization).where(Organization.organization_type == "national").order_by(Organization.created_at)
        )
        self.missing: dict[tuple[str, ...], str] = {}
        self.created: list[Organization] = []

    def _create(self, parent: Organization, code: str, type_: str) -> Organization:
        name = code
        if type_ == "municipality":  # Kobo codes look like <district>_<name>_<suffix>
            name = code.removeprefix(parent.code + "_")
        name = f"Ward {code}" if type_ == "ward" else name.replace("_", " ").strip().title()
        org = organizations.create(self.db, name=name, code=code, organization_type=type_, parent=parent, aliases=[])
        self.index[parent.id, organizations.normalise(code)] = org
        self.created.append(org)
        return org

    def resolve(self, values: dict[str, Any]) -> Organization | None:
        org = self.root
        trail: tuple[str, ...] = ()
        for type_, key in LEVELS:
            if org is None:
                return None
            trail = (*trail, values[key])
            found = self.index.get((org.id, organizations.normalise(values[key])))
            if found is None:
                if not (self.create and self.allowed(org)):
                    self.missing[trail] = type_
                    return None
                found = self._create(org, values[key], type_)
            org = found
        assert org is not None
        ward = values["ward_no"]
        if ward is None:
            return org
        found = self.index.get((org.id, str(ward)))
        if found is None and self.create and self.allowed(org):
            found = self._create(org, str(ward), "ward")
        return found or org  # an unregistered ward stays at municipality level

    def allowed(self, org: Organization | None) -> bool:
        return org is not None and bool(self.scope.intersection(org.path))


def _same(column: Any, stored: Any, new: Any) -> bool:
    """Compare as the database would store it, so rounding never looks like a change."""
    if isinstance(new, Decimal) and stored is not None and column.type.scale is not None:
        new = new.quantize(Decimal(1).scaleb(-column.type.scale), ROUND_HALF_UP)
    return stored == new


def _differences(
    model: type[Submission | Child], kind: str, names: Iterable[str], match: dict[str, Any], row: Row, stored: SqlRow
) -> tuple[dict[str, Any], dict[str, Any]]:
    """New values and original cells of the chosen fields. Empty or unreadable cells keep the stored value."""
    values, raw = {}, {}
    for name in names:
        attribute = SHEETS[kind][name][0]
        new = row.values[attribute]
        if new is None or _same(model.__table__.c[attribute], getattr(stored, attribute), new):
            continue
        values[attribute] = new
        column = match["fields"][name]
        raw[column] = row.raw.get(column)
    return values, raw


class ChosenColumns:
    """Update only some columns of stored records, leaving everything else as it is."""

    def __init__(self, db: Session, mapping: Mapping, names: dict[str, list[str]], ids: Sequence[uuid.UUID]) -> None:
        self.mapping, self.names = mapping, names
        self.moves = "province" in names["submission"]
        self.submissions: dict[uuid.UUID, SqlRow] = {}
        self.children: dict[uuid.UUID, dict[str, SqlRow]] = {}
        submission, child = (
            [c for c in m.__table__.c if c.name not in ("raw", "created_at", "updated_at")] for m in (Submission, Child)
        )
        for part in chunks(ids):
            for s in db.execute(select(*submission).where(Submission.id.in_(part))):
                self.submissions[s.id] = s
            for c in db.execute(select(*child).where(Child.submission_id.in_(part))):
                self.children.setdefault(c.submission_id, {})[c.child_sn] = c

    def blocking(self, record: Record) -> list[Issue]:
        """Empty cells of columns that are not being updated do not matter for a stored record."""
        needed = {*self.names["submission"], "_uuid"}
        return [
            e
            for e in record.errors
            if not (e.sheet == "submission" and e.code == "missing_value" and e.field not in needed)
        ]

    def compare(self, record: Record, found: SqlRow, geography: Geography, issues: list[Issue]) -> Planned | None:
        """The changes for one stored record, or None when its new area is unknown."""
        stored = self.submissions[found.id]
        result = Planned("unchanged", record, found.organization_id, found)
        others = [n for n in self.names["submission"] if n not in LOCATION]
        match = self.mapping["submission"]
        result.values, result.raw = _differences(Submission, "submission", others, match, record.row, stored)
        if self.moves:
            new = {SHEETS["submission"][n][0]: record.row.values[SHEETS["submission"][n][0]] for n in LOCATION}
            before = {k: getattr(stored, k) for k in new}
            if new["ward_no"] is None and all(new[k] == before[k] for k in new if k != "ward_no"):
                new["ward_no"] = before["ward_no"]
            if new != before:
                org = geography.resolve(new)
                if org is None:
                    return None
                result.organization_id = org.id
                result.values |= new | {"organization_id": org.id}
                columns = [match["fields"][n] for n in LOCATION if n in match["fields"]]
                result.raw |= {c: record.row.raw.get(c) for c in columns}
        children = self.children.get(found.id, {})
        changes: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
        for row in record.children if self.names["child"] else ():
            child = children.get(row.values["child_sn"])
            if child is None:
                message = "This child is not in the stored submission, so nothing was updated for it"
                issues.append(Issue("child", row.number, "child_sn", "warning", "child_not_stored", message))
                continue
            values, raw = _differences(Child, "child", self.names["child"], self.mapping["child"], row, child)
            if values:
                changes[child.child_sn] = values, raw
        program_date = result.values.get("program_date", stored.program_date)
        for sn, child in children.items():
            values, raw = changes.get(sn, ({}, {}))
            if values or "program_date" in result.values:
                flags = quality_flags({**child._mapping, **values}, program_date)
                if flags != child.quality_flags:
                    values = values | {"quality_flags": flags}
            if values:
                result.children.append((child.id, values, raw))
        if result.values or result.children:
            result.action = "update"
        return result


def plan(
    db: Session, book: Workbook, dataset_id: uuid.UUID, geography: Geography, mapping: Mapping | None = None
) -> tuple[list[Planned], list[Issue]]:
    issues = list(book.issues)
    existing: dict[uuid.UUID, SqlRow] = {}
    fields = (
        Submission.id,
        Submission.root_uuid,
        Submission.kobo_uuid,
        Submission.content_hash,
        Submission.source_exported_at,
        Submission.organization_id,
        Organization.path,
    )
    for part in chunks([r for r in book.records if r.root_uuid and r.row.values["kobo_uuid"]]):
        ids = [i for r in part for i in (r.root_uuid, r.row.values["kobo_uuid"])]
        # Two lookups, not one OR: each is then answered from its own unique index.
        for column in (Submission.kobo_uuid, Submission.root_uuid):
            query = (
                select(*fields)
                .join(Organization, Organization.id == Submission.organization_id)
                .where(Submission.dataset_id == dataset_id, column.in_(ids))
            )
            for row in db.execute(query):
                existing[row.root_uuid] = existing[row.kobo_uuid] = row

    def issue(record: Record, field: str, severity: str, code: str, message: str) -> None:
        issues.append(Issue("submission", record.row.number, field, severity, code, message))

    names = chosen_updates(mapping)
    chosen = None
    if mapping and names:
        chosen = ChosenColumns(db, mapping, names, list({row.id for row in existing.values()}))

    def newer(found: SqlRow) -> bool:
        return bool(book.exported_at and found.source_exported_at and book.exported_at > found.source_exported_at)

    not_newer = "Differs from the stored record, but this export is not newer. The stored record was kept."
    planned = []
    for record in book.records:
        match = existing.get(record.root_uuid) or existing.get(record.row.values["kobo_uuid"])  # type: ignore[arg-type]
        if chosen and match:
            if blocking := chosen.blocking(record):
                issues += blocking
                planned.append(Planned("invalid", record))
                continue
            if not geography.scope.intersection(match.path):
                issue(record, "palika", "error", "outside_scope", "This record belongs to an area you do not manage")
                planned.append(Planned("invalid", record))
                continue
            result = chosen.compare(record, match, geography, issues)
            if result is None:
                issue(record, "palika", "error", "geography_not_found", "No organization matches the new area")
                result = Planned("unmapped", record)
            elif result.organization_id != match.organization_id and not geography.allowed(
                db.get(Organization, result.organization_id)
            ):
                issue(record, "palika", "error", "outside_scope", "The new area is one you do not manage")
                result = Planned("invalid", record)
            elif result.action == "update" and not newer(match):
                issue(record, "_uuid", "conflict", "not_newer", not_newer)
                result.action = "conflict"
            planned.append(result)
            continue
        if record.errors:
            issues += record.errors
            planned.append(Planned("invalid", record))
            continue
        values = record.row.values
        org = geography.resolve(values)
        if org is None:
            place = " / ".join(values[k] for k in ("province_code", "district_code", "palika_code"))
            issue(record, "palika", "error", "geography_not_found", f"No organization matches {place}")
            planned.append(Planned("unmapped", record))
            continue
        found = match
        if not geography.allowed(org) or (found and not geography.scope.intersection(found.path)):
            issue(record, "palika", "error", "outside_scope", "This record belongs to an area you do not manage")
            planned.append(Planned("invalid", record))
            continue
        if found is None:
            action = "new"
        elif found.content_hash == record.content_hash:
            action = "unchanged"
        elif newer(found):
            action = "update"
        else:
            action = "conflict"
            issue(record, "_uuid", "conflict", "not_newer", not_newer)
        planned.append(Planned(action, record, org.id, found))
    return planned, issues


def save_issues(db: Session, batch: ImportBatch, issues: list[Issue]) -> None:
    db.execute(delete(ImportError_).where(ImportError_.batch_id == batch.id))
    order = {"error": 0, "conflict": 1, "warning": 2}
    stored = sorted(issues, key=lambda i: order[i.severity])[:MAX_STORED_ISSUES]
    for part in chunks(stored):
        db.execute(insert(ImportError_), [{"batch_id": batch.id, **i.__dict__} for i in part])


def preview(db: Session, batch: ImportBatch, book: Workbook, scope: Iterable[uuid.UUID]) -> None:
    geography = Geography(db, scope)
    planned, issues = plan(db, book, batch.dataset_id, geography, batch.field_mapping)
    counts = Counter(p.action for p in planned)
    known = {
        (f.sheet, f.name) for f in db.scalars(select(DatasetField).where(DatasetField.dataset_id == batch.dataset_id))
    }
    batch.source_exported_at = book.exported_at
    batch.total_records = len(planned)
    batch.preview = {
        "sheets": book.sheet_rows,
        "columns": {
            sheet: [{"name": n, "mapped_to": m, "is_new": (sheet, n) not in known} for n, m in cols.items()]
            for sheet, cols in book.columns.items()
        },
        "counts": {
            "total": len(planned),
            "valid": len(planned) - counts["invalid"] - counts["unmapped"],
            "invalid": counts["invalid"],
            "new": counts["new"],
            "existing": counts["update"] + counts["unchanged"] + counts["conflict"],
            "updated": counts["update"],
            "unchanged": counts["unchanged"],
            "conflicts": counts["conflict"],
            "geography_failures": counts["unmapped"],
            "duplicates_in_file": sum(i.code == "duplicate_in_file" for i in issues),
            "missing_required": sum(i.code == "missing_value" for i in issues),
            "warnings": sum(i.severity == "warning" for i in issues),
            "children": sum(len(p.record.children) for p in planned),
            "quality_flagged": sum(bool(c.values["quality_flags"]) for p in planned for c in p.record.children),
        },
        "missing_organizations": [
            {"type": t, "path": list(trail)} for trail, t in sorted(geography.missing.items())[:200]
        ],
        # No names, phone numbers or places in the sample.
        "sample": [
            {
                "row": p.record.row.number,
                "action": p.action,
                "program_date": str(p.record.row.values["program_date"] or ""),
                "province": p.record.row.values["province_code"],
                "district": p.record.row.values["district_code"],
                "palika": p.record.row.values["palika_code"],
                "ward": p.record.row.values["ward_no"],
                "children": len(p.record.children),
            }
            for p in planned[:SAMPLE_ROWS]
        ],
    }
    save_issues(db, batch, issues)


def _json(value: Any) -> Any:
    return value if value is None or isinstance(value, bool | int | float | str | list | dict) else str(value)


def _snapshot(db: Session, submission_id: uuid.UUID) -> dict:
    def dump(row: Any) -> dict:
        return {c.key: _json(getattr(row, c.key)) for c in row.__table__.columns}

    submission = db.get_one(Submission, submission_id, populate_existing=True)
    result = {
        "submission": dump(submission),
        "children": [dump(c) for c in db.scalars(select(Child).where(Child.submission_id == submission_id))],
        "health_workers": [
            dump(w) for w in db.scalars(select(HealthWorker).where(HealthWorker.submission_id == submission_id))
        ],
    }
    db.expunge(submission)
    return result


def _insert_details(db: Session, items: Sequence[tuple[uuid.UUID, Planned]]) -> None:
    children = [
        {"id": uuid.uuid4(), "submission_id": sid, "organization_id": p.organization_id, "raw": c.raw, **c.values}
        for sid, p in items
        for c in p.record.children
    ]
    workers = [
        {
            "id": uuid.uuid4(),
            "submission_id": sid,
            "organization_id": p.organization_id,
            "position": n,
            "raw": w.raw,
            **w.values,
        }
        for sid, p in items
        for n, w in enumerate(p.record.workers, start=1)
    ]
    if children:
        db.execute(insert(Child), children)
    if workers:
        db.execute(insert(HealthWorker), workers)


def _columns(p: Planned, batch: ImportBatch) -> dict[str, Any]:
    result = {
        **p.record.row.values,
        "organization_id": p.organization_id,
        "content_hash": p.record.content_hash,
        "source_exported_at": batch.source_exported_at,
        "last_batch_id": batch.id,
        "raw": p.record.row.raw,
    }
    if p.existing and result["root_uuid"] == result["kobo_uuid"]:
        # The file may only have given one identifier. Keep both, or the next Kobo export would not find the record.
        result |= {"root_uuid": p.existing.root_uuid, "kobo_uuid": p.existing.kobo_uuid}
    return result


def _update_chosen(db: Session, p: Planned, batch: ImportBatch) -> None:
    assert p.existing is not None
    db.execute(
        update(Submission)
        .where(Submission.id == p.existing.id)
        .values(
            **p.values,
            raw=Submission.raw.concat(literal(p.raw, JSONB)),
            # Matches no file, so a later full import still compares and applies the other columns.
            content_hash=hashlib.sha256(f"{batch.id}:{p.existing.content_hash}".encode()).hexdigest(),
            source_exported_at=batch.source_exported_at,
            last_batch_id=batch.id,
            updated_at=func.now(),
        )
    )
    for child_id, values, raw in p.children:
        statement = update(Child).where(Child.id == child_id)
        db.execute(statement.values(**values, raw=Child.raw.concat(literal(raw, JSONB))))


def apply(db: Session, batch: ImportBatch, book: Workbook, scope: Iterable[uuid.UUID]) -> list[Organization]:
    """Write everything in the caller's transaction: either the whole import lands or none of it."""
    # One import per dataset at a time, so classification cannot go stale while writing.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": str(batch.dataset_id)})
    add = batch.mode != "update_only"
    geography = Geography(db, scope, create=batch.create_missing_organizations and add)
    batch.source_exported_at = book.exported_at
    planned, issues = plan(db, book, batch.dataset_id, geography, batch.field_mapping)
    chosen = chosen_updates(batch.field_mapping) is not None

    new = [p for p in planned if p.action == "new"] if add else []
    for part in chunks(new):
        items = [(uuid.uuid4(), p) for p in part]
        db.execute(
            insert(Submission),
            [
                {"id": sid, "dataset_id": batch.dataset_id, "first_batch_id": batch.id, **_columns(p, batch)}
                for sid, p in items
            ],
        )
        _insert_details(db, items)

    updates = [p for p in planned if p.action == "update"] if batch.mode != "insert_only" else []
    for p in updates:
        assert p.existing is not None
        sid = p.existing.id
        db.add(
            SubmissionRevision(
                submission_id=sid,
                organization_id=p.organization_id,
                replaced_by_batch_id=batch.id,
                snapshot=_snapshot(db, sid),
            )
        )
        db.flush()
        if chosen:
            _update_chosen(db, p, batch)
            continue
        db.execute(delete(Child).where(Child.submission_id == sid))
        db.execute(delete(HealthWorker).where(HealthWorker.submission_id == sid))
        db.execute(update(Submission).where(Submission.id == sid).values(**_columns(p, batch), updated_at=func.now()))
        _insert_details(db, [(sid, p)])

    # A newer export confirming a record makes any export in between stale.
    # Chosen columns say nothing about the rest of the record.
    if book.exported_at and not chosen:
        confirmed = [p.existing.id for p in planned if p.action == "unchanged" and p.existing]
        for ids in chunks(confirmed):
            db.execute(
                update(Submission)
                .where(Submission.id.in_(ids), Submission.source_exported_at < book.exported_at)
                .values(source_exported_at=book.exported_at, updated_at=Submission.updated_at)
            )

    failed = sum(p.action in ("invalid", "unmapped") for p in planned)
    batch.total_records = len(planned)
    batch.inserted_records, batch.updated_records, batch.failed_records = len(new), len(updates), failed
    batch.skipped_records = len(planned) - len(new) - len(updates) - failed
    save_issues(db, batch, issues)
    register_fields(db, batch, book)
    batch.status, batch.finished_at = "completed", datetime.now(UTC)
    return geography.created


def last_mapping(db: Session, dataset_id: uuid.UUID) -> dict | None:
    """The matches of the latest finished import, offered as suggestions for the next file."""
    return db.scalar(
        select(ImportBatch.field_mapping)
        .where(
            ImportBatch.dataset_id == dataset_id,
            ImportBatch.status == "completed",
            ImportBatch.field_mapping.is_not(None),
        )
        .order_by(ImportBatch.finished_at.desc())
        .limit(1)
    )


def register_fields(db: Session, batch: ImportBatch, book: Workbook) -> None:
    rows = []
    for sheet, columns in book.columns.items():
        specs = {attribute: (required, pii) for attribute, _, required, pii in SHEETS[sheet].values()}
        for name, attribute in columns.items():
            # Unknown columns are treated as sensitive until someone reviews them.
            required, sensitive = specs[attribute] if attribute else (False, True)
            rows.append(
                {
                    "id": uuid.uuid4(),
                    "dataset_id": batch.dataset_id,
                    "sheet": sheet,
                    "name": name[:200],
                    "mapped_to": attribute,
                    "is_required": required,
                    "is_sensitive": sensitive,
                    "first_seen_batch_id": batch.id,
                }
            )
    statement = pg_insert(DatasetField).values(rows)
    new = statement.excluded
    db.execute(
        statement.on_conflict_do_update(
            index_elements=["dataset_id", "sheet", "name"],
            set_={
                "mapped_to": new.mapped_to,
                "is_required": new.is_required,
                # A column once treated as personal stays so, whatever it is matched to later.
                "is_sensitive": DatasetField.is_sensitive | new.is_sensitive,
            },
        )
    )


def get_dataset(db: Session) -> Dataset:
    return db.scalars(select(Dataset).where(Dataset.code == "nutrition_screening")).one()
