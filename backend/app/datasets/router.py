from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic_core import to_json
from sqlalchemy import func, select

from app.auth.deps import Db, Principal, require
from app.common.config import get_settings
from app.datasets.query import AGE_GROUPS, CODE_FILTERS, Filters, record_query, submission_conditions, visible_columns
from app.imports.service import get_dataset
from app.models import Child, DatasetField, Submission

router = APIRouter(prefix="/data", tags=["data"])
Viewer = Annotated[Principal, Depends(require("data.view"))]
Entity = Literal["children", "submissions", "health_workers"]
CHUNK = 2000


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


def _plain(value: Any) -> Any:
    return float(value) if isinstance(value, Decimal) else value


@router.get("/{entity}")
def list_records(entity: Entity, params: Annotated[RecordParams, Query()], p: Viewer, db: Db) -> Response:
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
    head = {
        "total": total,
        "columns": [
            {"key": c.key, "label": c.label, "kind": c.kind, "masked": c.pii and not pii}
            for c in visible_columns(entity)
        ],
    }
    # A page can hold 100,000 rows, so it is read and encoded in parts instead of as one large list.
    rows = db.execute(
        query.offset((params.page - 1) * params.page_size).limit(params.page_size),
        execution_options={"yield_per": CHUNK},
    )
    keys = list(rows.keys())
    body = bytearray(to_json(head)[:-1] + b',"items":[')
    for number, part in enumerate(rows.partitions()):
        items = [{k: _plain(v) for k, v in zip(keys, row, strict=True)} for row in part]
        body += (b"," if number else b"") + to_json(items)[1:-1]
    body += b"]}"
    return Response(bytes(body), media_type="application/json")
