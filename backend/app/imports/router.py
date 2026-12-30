import csv
import hashlib
import io
import logging
import uuid
from pathlib import PurePosixPath, PureWindowsPath
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.service import record
from app.auth.deps import Db, Principal, require
from app.common.config import get_settings
from app.common.spreadsheet import safe_cell
from app.imports import template
from app.imports.parser import KEYS, LOCKED, OPTIONAL_SHEETS, SHEETS, UPDATABLE, WorkbookError, check_mapping
from app.imports.service import get_dataset
from app.imports.tasks import analyze_import, apply_import, inspect_import, upload_path
from app.models import ImportBatch, ImportError_, User
from app.organizations.scope import covers_everything, manageable_users

router = APIRouter(prefix="/imports", tags=["imports"])
Importer = Annotated[Principal, Depends(require("import.run"))]
log = logging.getLogger(__name__)


Name = Annotated[str, Field(min_length=1, max_length=500)]


class SheetMatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sheet: Name
    fields: dict[Name, Name] = Field(max_length=100)
    # Fields allowed to change stored records. Leave out everywhere to update all of them.
    update: list[Name] | None = Field(default=None, max_length=100)


class MatchIn(BaseModel):
    """Which sheet holds each kind of record, and which column fills each field."""

    model_config = ConfigDict(extra="forbid")
    submission: SheetMatch
    child: SheetMatch
    health_worker: SheetMatch | None = None


# What the matching screen offers, straight from the parser so the two cannot disagree.
TARGETS = [
    {
        "kind": kind,
        "optional": kind in OPTIONAL_SHEETS,
        "fields": [
            {
                "name": name,
                "type": type_,
                "required": required,
                "automatic": name in LOCKED,
                "updatable": kind in UPDATABLE and name not in KEYS,
            }
            for name, (_, type_, required, _) in fields.items()
        ],
    }
    for kind, fields in SHEETS.items()
]


class ConfirmIn(BaseModel):
    mode: Literal["insert_only", "upsert", "update_only"]
    create_missing_organizations: bool = False


def _out(b: ImportBatch, email: str | None = None, *, detail: bool = False) -> dict:
    keys = (
        "id", "file_name", "file_size", "checksum", "status", "mode", "source_exported_at", "total_records",
        "inserted_records", "updated_records", "skipped_records", "failed_records", "error", "created_at",
        "finished_at",
    )  # fmt: skip
    result = {k: getattr(b, k) for k in keys} | {"uploaded_by": email}
    if not detail:
        return result
    return result | {"preview": b.preview, "layout": b.layout, "field_mapping": b.field_mapping, "targets": TARGETS}


def _visible(db: Session, p: Principal):  # noqa: ANN202
    query = select(ImportBatch, User.email).join(User, User.id == ImportBatch.uploaded_by)
    if not covers_everything(db, p.scope):
        query = query.where(
            (ImportBatch.uploaded_by == p.user.id) | ImportBatch.uploaded_by.in_(manageable_users(p.scope))
        )
    return query


def _get(db: Session, batch_id: uuid.UUID, p: Principal) -> tuple[ImportBatch, str]:
    row = db.execute(_visible(db, p).where(ImportBatch.id == batch_id)).one_or_none()
    if row is None:
        raise HTTPException(404, "Import not found")
    return row[0], row[1]


def _dispatch(db: Session, batch: ImportBatch, task) -> None:  # noqa: ANN001
    try:
        task.delay(str(batch.id))
    except Exception:
        log.exception("could not queue import")
        db.execute(
            update(ImportBatch).where(ImportBatch.id == batch.id).values(status="failed", error="Could not be queued")
        )
        db.commit()
        upload_path(batch.id).unlink(missing_ok=True)
        raise HTTPException(503, "Background processing is unavailable. Try again shortly.") from None


@router.post("", status_code=202)
def upload(file: UploadFile, p: Importer, db: Db) -> dict:
    s = get_settings()
    # Browsers may send a full path; only the last part is kept, and never used as a disk path.
    name = PurePosixPath(PureWindowsPath(file.filename or "").name).name[:300]
    if not name.lower().endswith(".xlsx"):
        raise HTTPException(422, "Upload an .xlsx file exported from KoboToolbox")
    batch_id = uuid.uuid4()
    path = upload_path(batch_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    digest, size = hashlib.sha256(), 0
    try:
        with path.open("xb") as out:
            while chunk := file.file.read(1024 * 1024):
                size += len(chunk)
                if size > s.max_upload_mb * 1024 * 1024:
                    raise HTTPException(413, f"The file is larger than {s.max_upload_mb} MB")
                digest.update(chunk)
                out.write(chunk)
        with path.open("rb") as saved:
            if saved.read(4) != b"PK\x03\x04":
                raise HTTPException(422, "This is not an Excel .xlsx workbook")
        batch = ImportBatch(
            id=batch_id,
            dataset_id=get_dataset(db).id,
            file_name=name,
            file_size=size,
            checksum=digest.hexdigest(),
            uploaded_by=p.user.id,
            status="analyzing",
        )
        db.add(batch)
        db.flush()
        record(
            db, "import.uploaded", p.user, target_type="import", target_id=batch_id, ip=p.ip, checksum=batch.checksum
        )
        db.commit()
    except IntegrityError:
        path.unlink(missing_ok=True)
        raise HTTPException(409, "This exact file is already being processed. Finish or cancel that import.") from None
    except HTTPException:
        path.unlink(missing_ok=True)
        raise
    _dispatch(db, batch, inspect_import)
    return {"id": batch_id}


@router.get("")
def list_imports(
    p: Importer, db: Db, page: int = Query(1, ge=1, le=10_000), page_size: int = Query(25, ge=1, le=100)
) -> dict:
    query = _visible(db, p)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(ImportBatch.created_at.desc()).offset((page - 1) * page_size).limit(page_size))
    return {"total": total, "items": [_out(b, email) for b, email in rows]}


@router.get("/template.xlsx", response_class=Response)
def download_template(p: Importer, db: Db) -> Response:
    """An empty workbook with the expected columns, for data that is not in KoboToolbox."""
    return Response(
        template.build(db, p.scope),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="nutrition-import-template.xlsx"'},
    )


@router.get("/{batch_id}")
def get_import(batch_id: uuid.UUID, p: Importer, db: Db) -> dict:
    batch, email = _get(db, batch_id, p)
    issues = db.scalars(
        select(ImportError_).where(ImportError_.batch_id == batch.id).order_by(ImportError_.id).limit(50)
    )
    keys = ("sheet", "row_number", "field", "severity", "code", "message")
    return {
        **_out(batch, email, detail=True),
        "issue_count": db.scalar(
            select(func.count()).select_from(ImportError_).where(ImportError_.batch_id == batch.id)
        ),
        "issues": [{k: getattr(i, k) for k in keys} for i in issues],
    }


@router.put("/{batch_id}/mapping", status_code=202)
def match_fields(batch_id: uuid.UUID, body: MatchIn, p: Importer, db: Db) -> dict:
    """Save the confirmed matches and prepare the preview. Allowed again until the import is confirmed."""
    batch, _ = _get(db, batch_id, p)
    if batch.uploaded_by != p.user.id:
        raise HTTPException(403, "Only the person who uploaded this file can match its fields")
    if batch.status not in ("matching", "ready") or batch.layout is None:
        raise HTTPException(409, "The fields of this import can no longer be changed")
    try:
        mapping = check_mapping(batch.layout, body.model_dump(exclude_none=True))
    except WorkbookError as exc:
        raise HTTPException(422, str(exc)) from None
    changed = db.scalar(
        update(ImportBatch)
        .where(ImportBatch.id == batch.id, ImportBatch.status.in_(("matching", "ready")))
        .values(status="analyzing", field_mapping=mapping, preview=None, updated_at=func.now())
        .returning(ImportBatch.id)
    )
    if changed is None:
        raise HTTPException(409, "The fields of this import can no longer be changed")
    record(db, "import.matched", p.user, target_type="import", target_id=batch.id, ip=p.ip, mapping=mapping)
    db.commit()
    _dispatch(db, batch, analyze_import)
    return {"id": batch.id}


@router.post("/{batch_id}/confirm", status_code=202)
def confirm(batch_id: uuid.UUID, body: ConfirmIn, p: Importer, db: Db) -> dict:
    batch, _ = _get(db, batch_id, p)
    if batch.uploaded_by != p.user.id:
        raise HTTPException(403, "Only the person who uploaded this file can confirm it")
    if body.create_missing_organizations and not p.can("organizations.manage"):
        raise HTTPException(403, "You do not have permission to create organizations")
    changed = db.scalar(
        update(ImportBatch)
        .where(ImportBatch.id == batch.id, ImportBatch.status == "ready")
        .values(
            status="queued",
            mode=body.mode,
            create_missing_organizations=body.create_missing_organizations,
            updated_at=func.now(),
        )
        .returning(ImportBatch.id)
    )
    if changed is None:
        raise HTTPException(409, "This import is not waiting for confirmation")
    record(db, "import.confirmed", p.user, target_type="import", target_id=batch.id, ip=p.ip, **body.model_dump())
    db.commit()
    _dispatch(db, batch, apply_import)
    return {"id": batch.id}


@router.post("/{batch_id}/cancel", status_code=204)
def cancel(batch_id: uuid.UUID, p: Importer, db: Db) -> None:
    batch, _ = _get(db, batch_id, p)
    changed = db.scalar(
        update(ImportBatch)
        .where(ImportBatch.id == batch.id, ImportBatch.status.in_(("matching", "ready")))
        .values(status="cancelled", finished_at=func.now())
        .returning(ImportBatch.id)
    )
    if changed is None:
        raise HTTPException(409, "Only an import waiting for confirmation can be cancelled")
    record(db, "import.cancelled", p.user, target_type="import", target_id=batch.id, ip=p.ip)
    db.commit()
    upload_path(batch.id).unlink(missing_ok=True)


@router.get("/{batch_id}/errors.csv")
def error_report(batch_id: uuid.UUID, p: Importer, db: Db) -> StreamingResponse:
    batch, _ = _get(db, batch_id, p)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["sheet", "row", "field", "severity", "code", "message"])
    for i in db.scalars(select(ImportError_).where(ImportError_.batch_id == batch.id).order_by(ImportError_.id)):
        writer.writerow(safe_cell(v) for v in (i.sheet, i.row_number, i.field, i.severity, i.code, i.message))
    return StreamingResponse(
        iter(["\ufeff" + out.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="import-{batch.id}-issues.csv"'},
    )
