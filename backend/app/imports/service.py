"""Decide what an import would do (plan) and do it (apply). Both use the same classification."""

import uuid
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Row as SqlRow
from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.imports.parser import SHEETS, Issue, Record, Workbook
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


def plan(db: Session, book: Workbook, dataset_id: uuid.UUID, geography: Geography) -> tuple[list[Planned], list[Issue]]:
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
    for part in chunks([r for r in book.records if not r.errors]):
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

    planned = []
    for record in book.records:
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
        found = existing.get(record.root_uuid) or existing.get(values["kobo_uuid"])  # type: ignore[arg-type]
        if not geography.allowed(org) or (found and not geography.scope.intersection(found.path)):
            issue(record, "palika", "error", "outside_scope", "This record belongs to an area you do not manage")
            planned.append(Planned("invalid", record))
            continue
        if found is None:
            action = "new"
        elif found.content_hash == record.content_hash:
            action = "unchanged"
        elif book.exported_at and found.source_exported_at and book.exported_at > found.source_exported_at:
            action = "update"
        else:
            action = "conflict"
            issue(
                record,
                "_uuid",
                "conflict",
                "not_newer",
                "Differs from the stored record, but this export is not newer. The stored record was kept.",
            )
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
    planned, issues = plan(db, book, batch.dataset_id, geography)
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
    return {
        **p.record.row.values,
        "organization_id": p.organization_id,
        "content_hash": p.record.content_hash,
        "source_exported_at": batch.source_exported_at,
        "last_batch_id": batch.id,
        "raw": p.record.row.raw,
    }


def apply(db: Session, batch: ImportBatch, book: Workbook, scope: Iterable[uuid.UUID]) -> list[Organization]:
    """Write everything in the caller's transaction: either the whole import lands or none of it."""
    # One import per dataset at a time, so classification cannot go stale while writing.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": str(batch.dataset_id)})
    geography = Geography(db, scope, create=batch.create_missing_organizations)
    batch.source_exported_at = book.exported_at
    planned, issues = plan(db, book, batch.dataset_id, geography)

    new = [p for p in planned if p.action == "new"]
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

    updates = [p for p in planned if p.action == "update"] if batch.mode == "upsert" else []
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
        db.execute(delete(Child).where(Child.submission_id == sid))
        db.execute(delete(HealthWorker).where(HealthWorker.submission_id == sid))
        db.execute(update(Submission).where(Submission.id == sid).values(**_columns(p, batch), updated_at=func.now()))
        _insert_details(db, [(sid, p)])

    # A newer export confirming a record makes any export in between stale.
    if book.exported_at:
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
