import logging
import shutil
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, text

from app.audit.service import record
from app.auth.deps import Current, Db, Principal, require
from app.common.config import get_settings
from app.common.db import get_engine
from app.common.redis import get_redis
from app.models import ApplicationSetting
from app.worker import celery

router = APIRouter()
log = logging.getLogger(__name__)
Admin = Annotated[Principal, Depends(require("settings.manage"))]
Label = Annotated[str, Field(min_length=1, max_length=100)]


class SettingsIn(BaseModel):
    platform_name: str = Field(min_length=1, max_length=100)
    code_labels: dict[Label, Label] = Field(default_factory=dict, max_length=500)


DEFAULTS: dict[str, Any] = {"platform_name": "Nutrition Data Platform", "code_labels": {}}


def _checks() -> dict[str, bool]:
    result = {}
    try:
        with get_engine().connect() as c:
            c.execute(text("SELECT 1"))
        result["database"] = True
    except Exception:
        log.exception("database health check failed")
        result["database"] = False
    try:
        result["redis"] = bool(get_redis().ping())
    except Exception:
        log.exception("redis health check failed")
        result["redis"] = False
    return result


@router.get("/health/live", tags=["health"])
def live() -> dict:
    return {"status": "ok"}


@router.get("/health/ready", tags=["health"])
def ready(response: Response) -> dict:
    checks = _checks()
    if not checks["database"]:
        response.status_code = 503
    return checks


@router.get("/system-health", tags=["health"])
def system_health(p: Admin) -> dict:
    result: dict[str, Any] = _checks()
    result["workers"] = 0
    if result["redis"]:
        try:
            result["workers"] = len(celery.control.ping(timeout=1) or [])
        except Exception:
            log.exception("worker health check failed")
    storage = get_settings().storage_dir
    storage.mkdir(parents=True, exist_ok=True)
    result["disk_free_gb"] = round(shutil.disk_usage(storage).free / 1e9, 1)
    return result


@router.get("/settings", tags=["settings"])
def read_settings(p: Current, db: Db) -> dict:
    return DEFAULTS | {s.key: s.value["value"] for s in db.scalars(select(ApplicationSetting))}


@router.put("/settings", tags=["settings"])
def save_settings(body: SettingsIn, p: Admin, db: Db) -> dict:
    for key, value in body.model_dump().items():
        db.merge(ApplicationSetting(key=key, value={"value": value}))
    record(db, "settings.updated", p.user, target_type="settings", ip=p.ip)
    db.commit()
    return body.model_dump()
