import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.audit.service import record
from app.auth.deps import Db, Principal, require
from app.common.bs import NEPAL, to_bs
from app.datasets.query import Filters, visible_columns
from app.exports.tasks import export_path, run_export
from app.models import ExportJob
from app.organizations.scope import get_org

router = APIRouter(prefix="/exports", tags=["exports"])
Exporter = Annotated[Principal, Depends(require("data.export", "data.view"))]
MAX_ACTIVE = 3
log = logging.getLogger(__name__)


class ExportIn(BaseModel):
    entity: Literal["children", "submissions", "health_workers"]
    file_format: Literal["xlsx", "csv"]
    filters: Filters = Field(default_factory=Filters)
    columns: list[str] = Field(default_factory=list, max_length=100)


def _out(j: ExportJob) -> dict:
    keys = (
        "id", "entity", "file_format", "filters", "status", "row_count", "error", "created_at", "expires_at",
        "includes_pii",
    )  # fmt: skip
    return {k: getattr(j, k) for k in keys}


@router.post("", status_code=202)
def create_export(body: ExportIn, p: Exporter, db: Db) -> dict:
    columns = [c.key for c in visible_columns(body.entity, body.columns)]
    if body.filters.organization_id:
        get_org(db, body.filters.organization_id, p.scope)
    active = db.scalar(
        select(func.count())
        .select_from(ExportJob)
        .where(ExportJob.user_id == p.user.id, ExportJob.status.in_(("queued", "running")))
    )
    if (active or 0) >= MAX_ACTIVE:
        raise HTTPException(429, "Wait for your current exports to finish")
    job = ExportJob(
        id=uuid.uuid4(),
        user_id=p.user.id,
        entity=body.entity,
        file_format=body.file_format,
        filters=body.filters.model_dump(mode="json", exclude_none=True),
        columns=columns,
        scope=list(p.scope),
        status="queued",
    )
    db.add(job)
    db.commit()
    try:
        run_export.delay(str(job.id))
    except Exception:
        log.exception("could not queue export")
        job.status, job.error = "failed", "Could not be queued"
        db.commit()
        raise HTTPException(503, "Background processing is unavailable. Try again shortly.") from None
    return {"id": job.id}


@router.get("")
def list_exports(p: Exporter, db: Db) -> list[dict]:
    query = select(ExportJob).where(ExportJob.user_id == p.user.id).order_by(ExportJob.created_at.desc()).limit(50)
    return [_out(j) for j in db.scalars(query)]


@router.get("/{job_id}/download")
def download(job_id: uuid.UUID, p: Exporter, db: Db) -> FileResponse:
    job = db.scalar(select(ExportJob).where(ExportJob.id == job_id, ExportJob.user_id == p.user.id))
    if job is None:
        raise HTTPException(404, "Export not found")
    if job.status != "completed" or not job.expires_at or job.expires_at < datetime.now(UTC):
        raise HTTPException(410, "This export is no longer available")
    if set(job.scope) != set(p.scope) or (job.includes_pii and not p.can("data.view_pii")):
        raise HTTPException(403, "Your access changed after this export was made. Create a new one.")
    path = export_path(job)
    if not path.is_file():
        raise HTTPException(410, "This export is no longer available")
    record(
        db,
        "export.downloaded",
        p.user,
        target_type="export",
        target_id=job.id,
        ip=p.ip,
        entity=job.entity,
        filters=job.filters,
        organizations=[o.name for o in p.user.organizations],
        row_count=job.row_count,
        includes_personal_data=job.includes_pii,
    )
    db.commit()
    day = job.created_at.astimezone(NEPAL).date()
    return FileResponse(path, filename=f"{job.entity}-{day}-AD-{to_bs(day)}-BS.{job.file_format}")
