"""The single definition of 'inside a user's area'. Used by every query; mirrored by RLS."""

import uuid
from collections.abc import Collection

from fastapi import HTTPException
from sqlalchemy import Select, cast, func, select
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Session

from app.models import Organization, User, user_organization_assignments


def uuid_array(ids: Collection[uuid.UUID]):  # noqa: ANN201
    return cast(list(ids), ARRAY(UUID(as_uuid=True)))


def in_scope(scope: Collection[uuid.UUID]):  # noqa: ANN201
    return Organization.path.overlap(uuid_array(scope))


def scoped_org_ids(scope: Collection[uuid.UUID]) -> Select[uuid.UUID]:
    """Ids of the assigned organisations and all their descendants."""
    return select(Organization.id).where(in_scope(scope))


def get_org(db: Session, org_id: uuid.UUID, scope: Collection[uuid.UUID]) -> Organization:
    """Load an organisation, or 404 when it is missing or outside the scope (indistinguishable)."""
    org = db.scalar(select(Organization).where(Organization.id == org_id, in_scope(scope)))
    if org is None:
        raise HTTPException(404, "Organization not found")
    return org


def covers_everything(db: Session, scope: Collection[uuid.UUID]) -> bool:
    outside = select(Organization.id).where(~in_scope(scope)).limit(1)
    return bool(scope) and db.scalar(outside) is None


def manageable_users(scope: Collection[uuid.UUID]) -> Select[uuid.UUID]:
    """Users with at least one assignment, all of them inside the scope."""
    a = user_organization_assignments
    outside = select(a.c.user_id).join(Organization, Organization.id == a.c.organization_id).where(~in_scope(scope))
    return select(User.id).where(User.id.in_(select(a.c.user_id)), User.id.not_in(outside))


def count_in_scope(db: Session, ids: Collection[uuid.UUID], scope: Collection[uuid.UUID]) -> int:
    return db.scalar(select(func.count()).where(Organization.id.in_(ids), in_scope(scope))) or 0
