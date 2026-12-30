import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.audit.service import record
from app.auth.deps import Current, Db, Principal, require
from app.common.redis import bump_data_version
from app.models import Organization
from app.organizations import service
from app.organizations.scope import get_org, in_scope

router = APIRouter(prefix="/organizations", tags=["organizations"])
Manager = Annotated[Principal, Depends(require("organizations.manage"))]
Name = Annotated[str, Field(min_length=1, max_length=200)]
Code = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[\w\- ]+$")]


class OrgIn(BaseModel):
    name: Name
    code: Code
    organization_type: Literal["province", "district", "municipality", "ward"]
    parent_id: uuid.UUID
    aliases: list[Code] = Field(default_factory=list, max_length=20)


class OrgPatch(BaseModel):
    name: Name | None = None
    code: Code | None = None
    parent_id: uuid.UUID | None = None
    aliases: list[Code] | None = Field(None, max_length=20)
    is_active: bool | None = None


def _out(o: Organization) -> dict:
    return {
        "id": o.id,
        "name": o.name,
        "code": o.code,
        "organization_type": o.organization_type,
        "parent_id": o.parent_id,
        "path": o.path,
        "aliases": o.aliases,
        "is_active": o.is_active,
    }


@router.get("")
def list_organizations(p: Current, db: Db) -> list[dict]:
    """The caller's authorised subtree(s) only."""
    rows = db.scalars(select(Organization).where(in_scope(p.scope)).order_by(Organization.name))
    return [_out(o) for o in rows]


@router.post("", status_code=201)
def create_organization(body: OrgIn, p: Manager, db: Db) -> dict:
    parent = get_org(db, body.parent_id, p.scope)
    if not service.valid_parent(body.organization_type, parent):
        raise HTTPException(422, f"A {body.organization_type} cannot be placed under a {parent.organization_type}")
    try:
        org = service.create(
            db,
            name=body.name,
            code=body.code,
            organization_type=body.organization_type,
            parent=parent,
            aliases=body.aliases,
        )
    except IntegrityError:
        raise HTTPException(409, "That code is already used under this parent") from None
    record(db, "organization.created", p.user, target_type="organization", target_id=org.id, ip=p.ip, name=org.name)
    db.commit()
    bump_data_version()
    return _out(org)


@router.patch("/{org_id}")
def update_organization(org_id: uuid.UUID, body: OrgPatch, p: Manager, db: Db) -> dict:
    org = get_org(db, org_id, p.scope)
    if org.id in p.scope and (body.is_active is False or body.parent_id):
        raise HTTPException(403, "You cannot move or deactivate an organization you are assigned to")
    changes = body.model_dump(exclude_unset=True, exclude_none=True, mode="json")
    if body.parent_id and body.parent_id != org.parent_id:
        parent = get_org(db, body.parent_id, p.scope)
        if org.id in parent.path or not service.valid_parent(org.organization_type, parent):
            raise HTTPException(422, "That is not a valid parent for this organization")
    try:
        for key in ("name", "code", "aliases", "is_active"):
            if key in changes:
                setattr(org, key, changes[key])
        db.flush()
        if body.parent_id and body.parent_id != org.parent_id:
            service.move(db, org, parent)
    except IntegrityError:
        raise HTTPException(409, "That code is already used under this parent") from None
    record(db, "organization.updated", p.user, target_type="organization", target_id=org.id, ip=p.ip, changes=changes)
    db.commit()
    bump_data_version()
    return _out(org)
