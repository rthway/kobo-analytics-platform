import uuid
from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from app.auth.deps import Db, Principal, require
from app.models import AuditLog
from app.organizations.scope import covers_everything, manageable_users

router = APIRouter(prefix="/audit-logs", tags=["audit"])


@router.get("")
def list_audit_logs(
    p: Annotated[Principal, Depends(require("audit.view"))],
    db: Db,
    action: str | None = Query(None, max_length=60),
    user_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = Query(1, ge=1, le=100_000),
    page_size: int = Query(50, ge=1, le=200),
) -> dict:
    query = select(AuditLog)
    if not covers_everything(db, p.scope):
        # Local administrators see activity of the users they administer, not the whole platform.
        query = query.where(AuditLog.user_id.in_(manageable_users(p.scope)))
    if action:
        query = query.where(AuditLog.action.startswith(action, autoescape=True))
    if user_id:
        query = query.where(AuditLog.user_id == user_id)
    if date_from:
        query = query.where(AuditLog.created_at >= date_from)
    if date_to:
        query = query.where(AuditLog.created_at < date_to + timedelta(days=1))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size))
    return {
        "total": total,
        "items": [
            {
                "id": a.id,
                "created_at": a.created_at,
                "user_email": a.user_email,
                "action": a.action,
                "target_type": a.target_type,
                "target_id": a.target_id,
                "ip_address": a.ip_address,
                "details": a.details,
            }
            for a in rows
        ],
    }
