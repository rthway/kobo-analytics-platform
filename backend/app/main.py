import logging
import time
import uuid

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.analytics.router import router as analytics
from app.audit.router import router as audit
from app.auth.router import router as auth
from app.common.config import get_settings
from app.common.logging import configure_logging, request_id
from app.common.router import router as common
from app.datasets.router import router as datasets
from app.exports.router import router as exports
from app.imports.router import router as imports
from app.organizations.router import router as organizations
from app.users.router import router as users

log = logging.getLogger("app.request")


def create_app() -> FastAPI:
    configure_logging()
    settings = get_settings()
    docs = settings.environment != "production"
    app = FastAPI(
        title="Nutrition Data Platform API",
        version="1.0.0",
        docs_url="/api/docs" if docs else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs else None,
    )
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "X-Requested-With"],
        )

    @app.middleware("http")
    async def observe(request: Request, call_next):  # noqa: ANN001, ANN202
        rid = uuid.uuid4().hex
        token, started = request_id.set(rid), time.perf_counter()
        try:
            try:
                response = await call_next(request)
            except Exception:
                log.exception("unhandled error")
                response = JSONResponse({"detail": "Something went wrong", "request_id": rid}, status_code=500)
            # The path has no query string: filters and search text can be personal data.
            log.info(
                "request",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000),
                },
            )
        finally:
            request_id.reset(token)
        response.headers["X-Request-ID"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    api = APIRouter(prefix="/api")
    for router in (auth, users, organizations, imports, datasets, analytics, exports, audit, common):
        api.include_router(router)
    app.include_router(api)
    return app


app = create_app()
