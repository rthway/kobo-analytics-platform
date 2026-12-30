from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select

from app.auth.deps import Db, Principal, require
from app.common.config import get_settings
from app.datasets.query import AGE_GROUPS, CODE_FILTERS, Filters, record_query, submission_conditions, visible_columns
from app.imports.service import get_dataset
from app.models import Child, DatasetField, Submission

router = APIRouter(prefix="/data", tags=["data"])
Viewer = Annotated[Principal, Depends(require("data.view"))]
Entity = Literal["children", "submissions", "health_workers"]


class RecordParams(Filters):
    page: int = 1
    page_size: int = 25
    search: str | None = None
    sort: str | None = None
    direction: Literal["asc", "desc"] = "asc"
    columns: list[str] | None = None


@router.get("/filter-options")
def filter_options(p: Annotated[Principal, Depends(require("dashboard.view"))], db: Db) -> dict:
    """Values that occur in the caller's own area."""
    where = submission_conditions(db, Filters(), p.scope)
    options: dict[str, list[str]] = {"age_group": list(AGE_GROUPS)}
    for key in CODE_FILTERS:
        column = getattr(Child, key)
        query = select(column).join(Submission, Submission.id == Child.submission_id).where(column.is_not(None), *where)
        options[key] = list(db.scalars(query.distinct().order_by(column).limit(200)))
    flag = func.unnest(Child.quality_flags).label("flag")
    flags = select(flag).join(Submission, Submission.id == Child.submission_id).where(*where).distinct()
    options["quality_flag"] = sorted(db.scalars(flags))
    return options


@router.get("/fields")
def dataset_fields(p: Viewer, db: Db) -> list[dict]:
    rows = db.scalars(
        select(DatasetField)
        .where(DatasetField.dataset_id == get_dataset(db).id)
        .order_by(DatasetField.sheet, DatasetField.name)
    )
    keys = ("sheet", "name", "mapped_to", "is_required", "is_sensitive")
    return [{k: getattr(f, k) for k in keys} for f in rows]


@router.get("/{entity}")
def list_records(entity: Entity, params: Annotated[RecordParams, Query()], p: Viewer, db: Db) -> dict:
    limit = get_settings().max_page_size
    if not (1 <= params.page_size <= limit and 1 <= params.page <= 100_000):
        raise HTTPException(422, f"page_size must be between 1 and {limit}")
    if params.search and len(params.search) > 100:
        raise HTTPException(422, "Search text is too long")
    columns = visible_columns(entity, params.columns)
    pii = p.can("data.view_pii")
    query = record_query(
        db, entity, params, p.scope, pii, columns, params.search, params.sort, params.direction == "desc"
    )
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    rows = db.execute(query.offset((params.page - 1) * params.page_size).limit(params.page_size))
    return {
        "total": total,
        "items": [dict(r._mapping) for r in rows],
        "columns": [
            {"key": c.key, "label": c.label, "kind": c.kind, "masked": c.pii and not pii}
            for c in visible_columns(entity)
        ],
    }
