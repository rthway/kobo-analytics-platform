import logging
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select, update

from app.audit.service import record
from app.auth.deps import user_permissions, user_scope
from app.common.config import get_settings
from app.common.db import system_session
from app.common.redis import bump_data_version
from app.imports import service
from app.imports.parser import WorkbookError, check_file, inspect, parse
from app.models import ImportBatch, User
from app.worker import celery

log = logging.getLogger(__name__)


def upload_path(batch_id: uuid.UUID) -> Path:
    return get_settings().uploads_dir / f"{batch_id}.xlsx"


def _fail(batch_id: uuid.UUID, message: str) -> None:
    with system_session() as db:
        db.execute(
            update(ImportBatch)
            .where(ImportBatch.id == batch_id)
            .values(status="failed", error=message, finished_at=datetime.now(UTC))
        )
        db.commit()
    upload_path(batch_id).unlink(missing_ok=True)


def _run(batch_id: uuid.UUID, expected: str, action: str) -> None:
    """Shared wrapper: re-check the uploader's access, then commit everything or nothing."""
    try:
        with system_session() as db:
            batch = db.scalar(select(ImportBatch).where(ImportBatch.id == batch_id).with_for_update())
            if batch is None or batch.status != expected:
                return  # cancelled, or delivered twice
            user = db.get_one(User, batch.uploaded_by)
            if not user.is_active or "import.run" not in user_permissions(user):
                raise WorkbookError("The uploader no longer has permission to import")
            scope = user_scope(user)
            if action == "inspect":
                batch.layout = inspect(upload_path(batch_id), service.last_mapping(db, batch.dataset_id))
                batch.status = "matching"
                db.commit()
                return
            book = parse(upload_path(batch_id), batch.field_mapping)
            if action == "analyze":
                service.preview(db, batch, book, scope)
                batch.status = "ready"
            else:
                if batch.create_missing_organizations and "organizations.manage" not in user_permissions(user):
                    raise WorkbookError("The uploader no longer has permission to create organizations")
                created = service.apply(db, batch, book, scope)
                for org in created:
                    record(
                        db,
                        "organization.created",
                        user,
                        target_type="organization",
                        target_id=org.id,
                        name=org.name,
                        import_batch=str(batch.id),
                    )
                record(
                    db,
                    "import.completed",
                    user,
                    target_type="import",
                    target_id=batch.id,
                    inserted=batch.inserted_records,
                    updated=batch.updated_records,
                    skipped=batch.skipped_records,
                    failed=batch.failed_records,
                )
            db.commit()
        if action == "apply":
            bump_data_version()
            # Original values live in the database; do not keep a second copy of personal data.
            upload_path(batch_id).unlink(missing_ok=True)
        log.info("import step finished", extra={"batch_id": str(batch_id), "event": action})
    except WorkbookError as exc:
        _fail(batch_id, str(exc))
    except Exception:
        log.exception("import step failed", extra={"batch_id": str(batch_id), "event": action})
        _fail(batch_id, "The import failed unexpectedly. Nothing was saved.")


@celery.task(name="imports.inspect")
def inspect_import(batch_id: str) -> None:
    key = uuid.UUID(batch_id)
    try:
        check_file(upload_path(key), get_settings().max_uncompressed_mb * 1024 * 1024)
    except WorkbookError as exc:
        _fail(key, str(exc))
        return
    _run(key, "analyzing", "inspect")


@celery.task(name="imports.analyze")
def analyze_import(batch_id: str) -> None:
    _run(uuid.UUID(batch_id), "analyzing", "analyze")


@celery.task(name="imports.apply")
def apply_import(batch_id: str) -> None:
    _run(uuid.UUID(batch_id), "queued", "apply")


@celery.task(name="imports.fail_stalled")
def fail_stalled() -> None:
    """Release batches whose worker died, and drop previews nobody confirmed."""
    now = datetime.now(UTC)
    with system_session() as db:
        stalled = db.scalars(
            select(ImportBatch.id)
            .where(ImportBatch.status.in_(("analyzing", "queued")), ImportBatch.updated_at < now - timedelta(hours=2))
            .with_for_update(skip_locked=True)
        ).all()
        forgotten = db.scalars(
            select(ImportBatch.id)
            .where(ImportBatch.status.in_(("matching", "ready")), ImportBatch.updated_at < now - timedelta(days=7))
            .with_for_update(skip_locked=True)
        ).all()
    for batch_id in stalled:
        _fail(batch_id, "Processing stopped unexpectedly. Nothing was saved. Upload the file again.")
    for batch_id in forgotten:
        _fail(batch_id, "The upload expired after 7 days without confirmation. Nothing was saved.")
