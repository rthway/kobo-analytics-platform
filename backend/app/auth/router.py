import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

import pyotp
from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import select, update

from app.audit.service import record
from app.auth.deps import Db, Principal, SignedIn, client_ip, user_permissions
from app.common.config import get_settings
from app.common.redis import hit_rate_limit
from app.common.security import (
    create_access_token,
    decrypt,
    encrypt,
    hash_password,
    hash_token,
    needs_rehash,
    new_token,
    verify_password,
)
from app.models import User, UserSession

router = APIRouter(prefix="/auth", tags=["auth"])
COOKIE = "refresh_token"
COOKIE_PATH = "/api/auth"


def check_password_policy(value: str) -> str:
    classes = sum(bool(re.search(p, value)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^\w\s]"))
    if len(value) < 12 or classes < 3:
        raise ValueError("Use at least 12 characters with three of: lower case, upper case, digits, symbols")
    return value


NewPassword = Annotated[str, Field(max_length=200), AfterValidator(check_password_policy)]


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)
    otp: str | None = Field(None, max_length=10)


class TokenOut(BaseModel):
    access_token: str
    expires_in: int


class PasswordIn(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: NewPassword


class CodeIn(BaseModel):
    code: str = Field(max_length=10)


class PasswordOnly(BaseModel):
    password: str = Field(max_length=200)


def _set_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(
        COOKIE,
        token,
        max_age=s.refresh_token_days * 86400,
        path=COOKIE_PATH,
        httponly=True,
        secure=s.cookie_secure,
        samesite="strict",
    )


def _token(user_id: uuid.UUID, session_id: uuid.UUID) -> TokenOut:
    return TokenOut(
        access_token=create_access_token(user_id, session_id),
        expires_in=get_settings().access_token_minutes * 60,
    )


def _accept_otp(user: User, code: str) -> bool:
    """Verify a TOTP code and burn it, so an observed code cannot be replayed."""
    if not user.mfa_secret:
        return False
    totp = pyotp.TOTP(decrypt(user.mfa_secret))
    now = int(datetime.now(UTC).timestamp()) // totp.interval
    for counter in (now - 1, now, now + 1):
        if counter > (user.mfa_last_counter or 0) and pyotp.utils.strings_equal(
            totp.generate_otp(counter), code.strip()
        ):
            user.mfa_last_counter = counter
            return True
    return False


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Db) -> TokenOut:
    s = get_settings()
    ip, now, email = client_ip(request), datetime.now(UTC), body.email.strip().lower()
    if hit_rate_limit(f"login:{ip}", s.login_rate_per_minute):
        raise HTTPException(429, "Too many attempts. Try again in a minute.")
    user = db.scalar(select(User).where(User.email == email).with_for_update())
    valid = verify_password(body.password, user.password_hash if user else None)
    locked = bool(user and user.locked_until and user.locked_until > now)

    def reject(reason: str) -> HTTPException:
        record(db, "auth.login_failed", user, ip=ip, reason=reason)
        db.commit()
        return HTTPException(401, "Email or password is incorrect, or the account is unavailable")

    def count_failure() -> None:
        assert user is not None
        user.failed_logins += 1
        if user.failed_logins >= s.max_failed_logins:
            user.locked_until = now + timedelta(minutes=s.lockout_minutes)
            user.failed_logins = 0
            record(db, "auth.account_locked", user, ip=ip)

    if user is None:
        raise reject("unknown_account")
    if locked:
        raise reject("locked")
    if not valid:
        count_failure()
        raise reject("bad_password")
    if not user.is_active:
        raise reject("inactive")
    if user.mfa_enabled:
        if not body.otp:
            raise HTTPException(401, "mfa_required")
        if not _accept_otp(user, body.otp):
            count_failure()
            raise reject("bad_otp")

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    user.failed_logins, user.locked_until, user.last_login_at = 0, None, now
    token = new_token()
    session = UserSession(
        id=uuid.uuid4(),
        user_id=user.id,
        token_hash=hash_token(token),
        ip_address=ip,
        user_agent=(request.headers.get("user-agent") or "")[:300],
        expires_at=now + timedelta(days=s.refresh_token_days),
    )
    db.add(session)
    record(db, "auth.login", user, ip=ip)
    db.commit()
    _set_cookie(response, token)
    return _token(user.id, session.id)


@router.post("/refresh")
def refresh(
    request: Request, response: Response, db: Db, x_requested_with: Annotated[str | None, Header()] = None
) -> TokenOut:
    # The custom header cannot be sent cross-site without a CORS preflight (CSRF defence in depth).
    token = request.cookies.get(COOKIE)
    if not token or not x_requested_with:
        raise HTTPException(401, "Not signed in")
    now, hashed = datetime.now(UTC), hash_token(token)
    session = db.scalar(select(UserSession).where(UserSession.token_hash == hashed).with_for_update())
    if session is None:
        reused = db.scalar(select(UserSession).where(UserSession.previous_token_hash == hashed).with_for_update())
        # Two tabs can refresh at the same moment; only later reuse is treated as theft.
        if reused and reused.revoked_at is None and now - reused.last_used_at > timedelta(seconds=20):
            reused.revoked_at = now
            record(db, "auth.refresh_reuse_detected", db.get(User, reused.user_id), ip=client_ip(request))
            db.commit()
        elif reused and reused.revoked_at is None and reused.expires_at > now:
            user = db.get(User, reused.user_id)
            if user and user.is_active:
                return _token(user.id, reused.id)
        raise HTTPException(401, "Not signed in")
    user = db.get(User, session.user_id)
    if session.revoked_at or session.expires_at <= now or user is None or not user.is_active:
        raise HTTPException(401, "Not signed in")
    rotated = new_token()
    session.previous_token_hash, session.token_hash, session.last_used_at = hashed, hash_token(rotated), now
    db.commit()
    _set_cookie(response, rotated)
    return _token(user.id, session.id)


@router.post("/logout", status_code=204)
def logout(p: SignedIn, response: Response, db: Db) -> None:
    db.execute(update(UserSession).where(UserSession.id == p.session_id).values(revoked_at=datetime.now(UTC)))
    record(db, "auth.logout", p.user, ip=p.ip)
    db.commit()
    response.delete_cookie(COOKIE, path=COOKIE_PATH)


@router.get("/me")
def me(p: SignedIn) -> dict:
    u = p.user
    return {
        "id": u.id,
        "email": u.email,
        "full_name": u.full_name,
        "must_change_password": u.must_change_password,
        "mfa_enabled": u.mfa_enabled,
        "roles": [r.name for r in u.roles],
        "permissions": sorted(user_permissions(u)),
        "organizations": [
            {"id": o.id, "name": o.name, "organization_type": o.organization_type}
            for o in u.organizations
            if o.is_active
        ],
    }


@router.post("/change-password", status_code=204)
def change_password(body: PasswordIn, p: SignedIn, db: Db) -> None:
    _confirm_password(p, body.current_password)
    if body.new_password == body.current_password:
        raise HTTPException(422, "Choose a password you are not already using")
    p.user.password_hash = hash_password(body.new_password)
    p.user.must_change_password = False
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == p.user.id, UserSession.id != p.session_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    record(db, "auth.password_changed", p.user, ip=p.ip)
    db.commit()


def _confirm_password(p: Principal, password: str) -> None:
    if hit_rate_limit(f"confirm:{p.user.id}", 5):
        raise HTTPException(429, "Too many attempts. Try again in a minute.")
    if not verify_password(password, p.user.password_hash):
        raise HTTPException(422, "Current password is incorrect")


@router.get("/sessions")
def sessions(p: SignedIn, db: Db) -> list[dict]:
    rows = db.scalars(
        select(UserSession)
        .where(
            UserSession.user_id == p.user.id,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > datetime.now(UTC),
        )
        .order_by(UserSession.last_used_at.desc())
    )
    return [
        {
            "id": s.id,
            "ip_address": s.ip_address,
            "user_agent": s.user_agent,
            "last_used_at": s.last_used_at,
            "current": s.id == p.session_id,
        }
        for s in rows
    ]


@router.delete("/sessions/{session_id}", status_code=204)
def revoke_session(session_id: uuid.UUID, p: SignedIn, db: Db) -> None:
    db.execute(
        update(UserSession)
        .where(UserSession.id == session_id, UserSession.user_id == p.user.id)
        .values(revoked_at=datetime.now(UTC))
    )
    record(db, "auth.session_revoked", p.user, target_type="session", target_id=session_id, ip=p.ip)
    db.commit()


@router.post("/mfa/setup")
def mfa_setup(body: PasswordOnly, p: SignedIn, db: Db) -> dict:
    _confirm_password(p, body.password)
    if p.user.mfa_enabled:
        raise HTTPException(409, "Two-step verification is already on")
    secret = pyotp.random_base32()
    p.user.mfa_secret, p.user.mfa_last_counter = encrypt(secret), None
    db.commit()
    uri = pyotp.TOTP(secret).provisioning_uri(p.user.email, issuer_name="Nutrition Data Platform")
    return {"secret": secret, "uri": uri}


@router.post("/mfa/enable", status_code=204)
def mfa_enable(body: CodeIn, p: SignedIn, db: Db) -> None:
    if hit_rate_limit(f"confirm:{p.user.id}", 5):
        raise HTTPException(429, "Too many attempts. Try again in a minute.")
    if not _accept_otp(p.user, body.code):
        raise HTTPException(422, "That code is not correct")
    p.user.mfa_enabled = True
    record(db, "auth.mfa_enabled", p.user, ip=p.ip)
    db.commit()


@router.post("/mfa/disable", status_code=204)
def mfa_disable(body: PasswordOnly, p: SignedIn, db: Db) -> None:
    _confirm_password(p, body.password)
    p.user.mfa_enabled, p.user.mfa_secret = False, None
    record(db, "auth.mfa_disabled", p.user, ip=p.ip)
    db.commit()
