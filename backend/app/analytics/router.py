import contextlib
import hashlib
import json
from typing import Annotated, Literal

import redis
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.encoders import jsonable_encoder

from app.analytics import service
from app.auth.deps import Db, Principal, require
from app.common.config import get_settings
from app.common.redis import data_version, get_redis
from app.datasets.query import Filters

router = APIRouter(prefix="/analytics", tags=["analytics"])
Viewer = Annotated[Principal, Depends(require("dashboard.view"))]


class GeographyParams(Filters):
    level: Literal["province", "district", "municipality", "ward"] = "municipality"


class CrosstabParams(Filters):
    row: str
    column: str


@router.get("/dashboard")
def dashboard(f: Annotated[Filters, Query()], p: Viewer, db: Db) -> Response:
    key = None
    try:
        # The scope is part of the key: users share an entry only when they may see the same data.
        parts = [data_version(), [str(i) for i in p.scope], f.model_dump(mode="json")]
        key = "dash:" + hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()
        if cached := get_redis().get(key):
            return Response(cached, media_type="application/json")
    except redis.RedisError:
        key = None
    body = json.dumps(jsonable_encoder(service.dashboard(db, f, p.scope)), ensure_ascii=False)
    if key:
        with contextlib.suppress(redis.RedisError):
            get_redis().set(key, body, ex=get_settings().dashboard_cache_seconds)
    return Response(body, media_type="application/json")


@router.get("/geography")
def geography(f: Annotated[GeographyParams, Query()], p: Viewer, db: Db) -> list[dict]:
    return service.by_geography(db, f, p.scope, f.level)


@router.get("/crosstab")
def crosstab(f: Annotated[CrosstabParams, Query()], p: Viewer, db: Db) -> list[dict]:
    if f.row not in service.DIMENSIONS or f.column not in service.DIMENSIONS or f.row == f.column:
        raise HTTPException(422, "Choose two different known fields")
    return service.crosstab(db, f, p.scope, f.row, f.column)
