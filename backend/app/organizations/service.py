import uuid

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.models import ORG_TYPES, Organization, Submission


def create(
    db: Session, *, name: str, code: str, organization_type: str, parent: Organization | None, aliases: list[str]
) -> Organization:
    org_id = uuid.uuid4()
    org = Organization(
        id=org_id,
        name=name,
        code=code,
        organization_type=organization_type,
        parent_id=parent.id if parent else None,
        path=[*(parent.path if parent else []), org_id],
        aliases=aliases,
    )
    db.add(org)
    db.flush()
    if organization_type == "ward" and parent and code.isdigit():
        # Records already stored at municipality level move down to their new ward.
        db.execute(
            update(Submission)
            .where(Submission.organization_id == parent.id, Submission.ward_no == int(code))
            .values(organization_id=org.id)
        )
    return org


def valid_parent(organization_type: str, parent: Organization | None) -> bool:
    if parent is None:
        return organization_type == "national"
    return ORG_TYPES.index(parent.organization_type) < ORG_TYPES.index(organization_type)


def move(db: Session, org: Organization, parent: Organization) -> None:
    """Re-parent a subtree. Access follows automatically because scope is read from `path`."""
    org.parent_id = parent.id
    db.flush()
    db.execute(
        text(
            "UPDATE organizations SET path = CAST(:prefix AS uuid[]) || path[array_position(path, :id):]"
            " WHERE path @> ARRAY[CAST(:id AS uuid)]"
        ),
        {"prefix": [str(i) for i in parent.path], "id": org.id},
    )
    db.expire_all()


def by_code(db: Session) -> dict[tuple[uuid.UUID | None, str], Organization]:
    """(parent id, normalised code or alias) -> organisation, for matching imported geography."""
    result: dict[tuple[uuid.UUID | None, str], Organization] = {}
    for org in db.scalars(select(Organization)):
        for code in (org.code, *org.aliases):
            result.setdefault((org.parent_id, normalise(code)), org)
    return result


def normalise(code: str) -> str:
    return "_".join(code.strip().lower().replace("-", " ").replace("_", " ").split())
