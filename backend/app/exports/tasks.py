import csv
import logging
import uuid
from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from sqlalchemy import select, update

from app.audit.service import record
from app.auth.deps import user_permissions, user_scope
from app.common.bs import to_bs
from app.common.config import get_settings
from app.common.db import session_factory, set_scope
from app.common.spreadsheet import safe_cell
from app.datasets.query import Column, Filters, record_query, visible_columns
from app.models import ExportJob, User
from app.worker import celery

log = logging.getLogger(__name__)


def export_path(job: ExportJob) -> Path:
    return get_settings().exports_dir / f"{job.id}.{job.file_format}"


def _cell(value: Any) -> Any:
    if isinstance(value, list):
        value = ", ".join(value)
    if isinstance(value, datetime):
        value = value.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")  # labelled UTC in the header
    elif isinstance(value, date):
        value = value.isoformat()
    elif isinstance(value, Decimal):
        value = float(value)
    return safe_cell(value)


def _headers(columns: list[Column]) -> list[str]:
    result = []
    for c in columns:
        result.append(c.label + (" (UTC)" if c.kind == "datetime" else ""))
        if c.kind in ("date", "datetime"):
            result.append(f"{c.label} (BS)")
    return result


def _row(columns: list[Column], values: Sequence[Any]) -> list[Any]:
    """Each date is followed by its BS date. A masked date stays masked in both."""
    result = []
    for c, value in zip(columns, values, strict=True):
        result.append(_cell(value))
        if c.kind in ("date", "datetime"):
            result.append(to_bs(value) if isinstance(value, date) else _cell(value))
    return result


def _write(path: Path, file_format: str, headers: list[str], rows: Iterator[list[Any]]) -> int:
    count = 0
    if file_format == "csv":
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(headers)
            for row in rows:
                writer.writerow(row)
                count += 1
        return count
    book = Workbook(write_only=True)
    sheet = book.create_sheet("Data")
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
        count += 1
    book.save(path)
    return count


@celery.task(name="exports.run")
def run_export(job_id: str) -> None:
    key = uuid.UUID(job_id)
    path = None
    try:
        with session_factory()() as db:
            job = db.scalar(
                update(ExportJob)
                .where(ExportJob.id == key, ExportJob.status == "queued")
                .values(status="running")
                .returning(ExportJob)
            )
            if job is None:
                return
            db.commit()
            user = db.get_one(User, job.user_id)
            permissions = user_permissions(user)
            if not user.is_active or "data.export" not in permissions:
                raise PermissionError
            # Access as it is now, not as it was when the export was requested. RLS applies too.
            scope = user_scope(user)
            set_scope(db, scope)
            columns = visible_columns(job.entity, job.columns)
            pii = "data.view_pii" in permissions
            query = record_query(db, job.entity, Filters(**job.filters), scope, pii, columns)
            limit = get_settings().max_export_rows
            result = db.execute(query.limit(limit), execution_options={"yield_per": 1000})
            rows = (_row(columns, tuple(r)[1:]) for r in result)
            path = export_path(job)
            path.parent.mkdir(parents=True, exist_ok=True)
            count = _write(path, job.file_format, _headers(columns), rows)
            now = datetime.now(UTC)
            job.status, job.row_count, job.finished_at = "completed", count, now
            job.scope, job.includes_pii = list(scope), pii and any(c.pii for c in columns)
            job.expires_at = now + timedelta(hours=get_settings().export_retention_hours)
            if count == limit:
                job.error = f"Limited to the first {limit:,} rows. Narrow the filters to get the rest."
            record(
                db,
                "export.generated",
                user,
                target_type="export",
                target_id=job.id,
                entity=job.entity,
                format=job.file_format,
                filters=job.filters,
                organizations=[o.name for o in user.organizations],
                row_count=count,
                includes_personal_data=job.includes_pii,
            )
            db.commit()
        log.info("export finished", extra={"job_id": job_id})
    except Exception:
        log.exception("export failed", extra={"job_id": job_id})
        if path:
            path.unlink(missing_ok=True)
        with session_factory()() as db:
            db.execute(
                update(ExportJob)
                .where(ExportJob.id == key)
                .values(status="failed", error="The export could not be created", finished_at=datetime.now(UTC))
            )
            db.commit()


@celery.task(name="exports.cleanup")
def cleanup() -> None:
    now = datetime.now(UTC)
    with session_factory()() as db:
        for job in db.scalars(select(ExportJob).where(ExportJob.status == "completed", ExportJob.expires_at < now)):
            export_path(job).unlink(missing_ok=True)
            job.status = "expired"
        db.execute(
            update(ExportJob)
            .where(ExportJob.status.in_(("queued", "running")), ExportJob.created_at < now - timedelta(hours=2))
            .values(status="failed", error="Processing stopped unexpectedly", finished_at=now)
        )
        db.commit()
