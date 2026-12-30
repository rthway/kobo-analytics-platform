import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.service import record
from app.auth.deps import Db, Principal, require, user_permissions
from app.common.security import hash_password, temporary_password
from app.models import AuditLog, Organization, Permission, Role, User, UserSession
from app.organizations.scope import in_scope, manageable_users

router = APIRouter(tags=["users"])
Manager = Annotated[Principal, Depends(require("users.manage"))]
RoleManager = Annotated[Principal, Depends(require("roles.manage"))]
Email = Annotated[str, Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]


class UserIn(BaseModel):
    email: Email
    full_name: str = Field(min_length=1, max_length=200)
    role_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    organization_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)


class UserPatch(BaseModel):
    full_name: str | None = Field(None, min_length=1, max_length=200)
    role_ids: list[uuid.UUID] | None = Field(None, min_length=1, max_length=20)
    organization_ids: list[uuid.UUID] | None = Field(None, min_length=1, max_length=50)
    is_active: bool | None = None


class RoleIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field("", max_length=300)
    permissions: list[str] = Field(max_length=50)


def _out(u: User) -> dict:
    return {
        "id": u.id,
        "email": u.email,
        "full_name": u.full_name,
        "is_active": u.is_active,
        "mfa_enabled": u.mfa_enabled,
        "last_login_at": u.last_login_at,
        "locked_until": u.locked_until,
        "roles": [{"id": r.id, "name": r.name} for r in u.roles],
        "organizations": [
            {"id": o.id, "name": o.name, "organization_type": o.organization_type} for o in u.organizations
        ],
    }


def _target(db: Session, user_id: uuid.UUID, p: Principal, *, write: bool = True) -> User:
    user = db.scalar(select(User).where(User.id == user_id, User.id.in_(manageable_users(p.scope))))
    if user is None:
        raise HTTPException(404, "User not found")
    if write and user.id == p.user.id:
        raise HTTPException(403, "You cannot change your own access")
    if write and not user_permissions(user) <= p.permissions:
        raise HTTPException(403, "This user has permissions you do not have")
    return user


def _roles(db: Session, ids: list[uuid.UUID], p: Principal) -> list[Role]:
    roles = list(db.scalars(select(Role).where(Role.id.in_(ids))))
    if len(roles) != len(set(ids)):
        raise HTTPException(422, "Unknown role")
    if not {x.code for r in roles for x in r.permissions} <= p.permissions:
        raise HTTPException(403, "You cannot grant permissions you do not have")
    return roles


def _organizations(db: Session, ids: list[uuid.UUID], p: Principal) -> list[Organization]:
    orgs = list(db.scalars(select(Organization).where(Organization.id.in_(ids), in_scope(p.scope))))
    if len(orgs) != len(set(ids)):
        raise HTTPException(403, "You can only assign organizations inside your own area")
    return orgs


def _revoke_sessions(db: Session, user_id: uuid.UUID) -> None:
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )


@router.get("/users")
def list_users(
    p: Manager,
    db: Db,
    search: str | None = Query(None, max_length=100),
    page: int = Query(1, ge=1, le=10_000),
    page_size: int = Query(25, ge=1, le=100),
) -> dict:
    query = select(User).where(User.id.in_(manageable_users(p.scope)))
    if search:
        query = query.where(
            or_(User.email.icontains(search, autoescape=True), User.full_name.icontains(search, autoescape=True))
        )
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(User.full_name, User.id).offset((page - 1) * page_size).limit(page_size))
    return {"items": [_out(u) for u in rows], "total": total}


@router.post("/users", status_code=201)
def create_user(body: UserIn, p: Manager, db: Db) -> dict:
    password = temporary_password()
    user = User(
        email=body.email.lower(),
        full_name=body.full_name,
        password_hash=hash_password(password),
        roles=_roles(db, body.role_ids, p),
        organizations=_organizations(db, body.organization_ids, p),
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "A user with that email already exists") from None
    record(
        db,
        "user.created",
        p.user,
        target_type="user",
        target_id=user.id,
        ip=p.ip,
        roles=[r.name for r in user.roles],
        organizations=[o.name for o in user.organizations],
    )
    db.commit()
    return {**_out(user), "temporary_password": password}  # shown once, never stored


@router.patch("/users/{user_id}")
def update_user(user_id: uuid.UUID, body: UserPatch, p: Manager, db: Db) -> dict:
    user = _target(db, user_id, p)
    if body.full_name:
        user.full_name = body.full_name
    if body.role_ids is not None:
        before = [r.name for r in user.roles]
        user.roles = _roles(db, body.role_ids, p)
        record(
            db,
            "user.roles_changed",
            p.user,
            target_type="user",
            target_id=user.id,
            ip=p.ip,
            before=before,
            after=[r.name for r in user.roles],
        )
    if body.organization_ids is not None:
        before = [o.name for o in user.organizations]
        user.organizations = _organizations(db, body.organization_ids, p)
        record(
            db,
            "user.organizations_changed",
            p.user,
            target_type="user",
            target_id=user.id,
            ip=p.ip,
            before=before,
            after=[o.name for o in user.organizations],
        )
    if body.is_active is not None and body.is_active != user.is_active:
        user.is_active = body.is_active
        if not body.is_active:
            _revoke_sessions(db, user.id)
        action = "user.activated" if body.is_active else "user.deactivated"
        record(db, action, p.user, target_type="user", target_id=user.id, ip=p.ip)
    db.commit()
    return _out(user)


@router.post("/users/{user_id}/reset-password")
def reset_password(user_id: uuid.UUID, p: Manager, db: Db) -> dict:
    user = _target(db, user_id, p)
    password = temporary_password()
    user.password_hash, user.must_change_password = hash_password(password), True
    user.failed_logins, user.locked_until = 0, None
    _revoke_sessions(db, user.id)
    record(db, "user.password_reset", p.user, target_type="user", target_id=user.id, ip=p.ip)
    db.commit()
    return {"temporary_password": password}


@router.get("/users/{user_id}/activity")
def user_activity(user_id: uuid.UUID, p: Manager, db: Db) -> list[dict]:
    user = _target(db, user_id, p, write=False)
    rows = db.scalars(select(AuditLog).where(AuditLog.user_id == user.id).order_by(AuditLog.id.desc()).limit(100))
    return [
        {"id": a.id, "created_at": a.created_at, "action": a.action, "ip_address": a.ip_address, "details": a.details}
        for a in rows
    ]


def _role_out(r: Role) -> dict:
    return {
        "id": r.id,
        "name": r.name,
        "description": r.description,
        "is_system": r.is_system,
        "permissions": sorted(x.code for x in r.permissions),
    }


@router.get("/roles")
def list_roles(p: Manager, db: Db) -> dict:
    roles = [_role_out(r) for r in db.scalars(select(Role).order_by(Role.name))]
    for role in roles:
        role["grantable"] = set(role["permissions"]) <= p.permissions
    permissions = [
        {"code": x.code, "description": x.description} for x in db.scalars(select(Permission).order_by(Permission.code))
    ]
    return {"roles": roles, "permissions": permissions}


def _permissions(db: Session, codes: list[str], p: Principal) -> list[Permission]:
    if not set(codes) <= p.permissions:
        raise HTTPException(403, "You cannot grant permissions you do not have")
    return list(db.scalars(select(Permission).where(Permission.code.in_(codes))))


@router.post("/roles", status_code=201)
def create_role(body: RoleIn, p: RoleManager, db: Db) -> dict:
    role = Role(name=body.name, description=body.description, permissions=_permissions(db, body.permissions, p))
    db.add(role)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "A role with that name already exists") from None
    record(db, "role.created", p.user, target_type="role", target_id=role.id, ip=p.ip, permissions=body.permissions)
    db.commit()
    return _role_out(role)


@router.put("/roles/{role_id}")
def update_role(role_id: uuid.UUID, body: RoleIn, p: RoleManager, db: Db) -> dict:
    role = db.get(Role, role_id)
    if role is None:
        raise HTTPException(404, "Role not found")
    if role.is_system or role in p.user.roles:
        raise HTTPException(403, "Built-in roles and your own roles cannot be edited")
    before = sorted(x.code for x in role.permissions)
    role.name, role.description = body.name, body.description
    role.permissions = _permissions(db, body.permissions, p)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "A role with that name already exists") from None
    record(
        db,
        "role.updated",
        p.user,
        target_type="role",
        target_id=role.id,
        ip=p.ip,
        before=before,
        after=sorted(body.permissions),
    )
    db.commit()
    return _role_out(role)
