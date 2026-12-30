import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.config import get_settings
from app.common.db import get_db, set_scope
from app.common.redis import hit_rate_limit
from app.common.security import decode_access_token
from app.models import User, UserSession

Db = Annotated[Session, Depends(get_db)]
_bearer = HTTPBearer(auto_error=False)


@dataclass
class Principal:
    user: User
    session_id: uuid.UUID
    ip: str | None
    permissions: frozenset[str] = field(default_factory=frozenset)
    scope: tuple[uuid.UUID, ...] = ()

    def can(self, permission: str) -> bool:
        return permission in self.permissions


def user_permissions(user: User) -> frozenset[str]:
    return frozenset(p.code for r in user.roles for p in r.permissions)


def user_scope(user: User) -> tuple[uuid.UUID, ...]:
    return tuple(sorted(o.id for o in user.organizations if o.is_active))


def client_ip(request: Request) -> str | None:
    # Uvicorn resolves X-Forwarded-For, trusting only the proxy it is configured with.
    return request.client.host if request.client else None


def signed_in(
    request: Request, db: Db, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> Principal:
    unauthorized = HTTPException(401, "Not signed in", headers={"WWW-Authenticate": "Bearer"})
    if credentials is None:
        raise unauthorized
    try:
        claims = decode_access_token(credentials.credentials)
        user_id, session_id = uuid.UUID(claims["sub"]), uuid.UUID(claims["sid"])
    except (jwt.PyJWTError, ValueError):
        raise unauthorized from None
    # Checked on every request, so revocation and permission changes apply immediately.
    user = db.scalar(
        select(User)
        .join(UserSession, UserSession.user_id == User.id)
        .where(
            User.id == user_id,
            User.is_active,
            UserSession.id == session_id,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > datetime.now(UTC),
        )
    )
    if user is None:
        raise unauthorized
    if hit_rate_limit(f"api:{user.id}", get_settings().api_rate_per_minute):
        raise HTTPException(429, "Too many requests")
    principal = Principal(user, session_id, client_ip(request), user_permissions(user), user_scope(user))
    set_scope(db, principal.scope)
    return principal


def current(principal: Annotated[Principal, Depends(signed_in)]) -> Principal:
    if principal.user.must_change_password:
        raise HTTPException(403, "Password change required")
    return principal


def require(*permissions: str) -> Callable[..., Principal]:
    def check(principal: Annotated[Principal, Depends(current)]) -> Principal:
        if not all(principal.can(p) for p in permissions):
            raise HTTPException(403, "You do not have permission to do this")
        return principal

    return check


SignedIn = Annotated[Principal, Depends(signed_in)]
Current = Annotated[Principal, Depends(current)]
