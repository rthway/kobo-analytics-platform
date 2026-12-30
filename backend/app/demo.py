"""Demo areas, synthetic records and one user per level, for trying out access rules. Never for production."""

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import record
from app.common.config import get_settings
from app.common.security import hash_password, temporary_password
from app.imports.service import get_dataset
from app.models import Child, HealthWorker, ImportBatch, Organization, Role, Submission, User
from app.organizations import service

# code: (name, type, parent code, children screened directly there)
AREAS = {
    "demo_a": ("Demo Province A", "province", None, 0),
    "demo_a1": ("Demo District A1", "district", "demo_a", 0),
    "demo_a1_north": ("Demo Municipality A1 North", "municipality", "demo_a1", 3),
    "1": ("Demo Ward 1 (A1 North)", "ward", "demo_a1_north", 1),
    "2": ("Demo Ward 2 (A1 North)", "ward", "demo_a1_north", 2),
    "demo_a1_south": ("Demo Municipality A1 South", "municipality", "demo_a1", 4),
    "demo_a2": ("Demo District A2", "district", "demo_a", 0),
    "demo_a2_east": ("Demo Municipality A2 East", "municipality", "demo_a2", 5),
    "demo_b": ("Demo Province B", "province", None, 0),
    "demo_b1": ("Demo District B1", "district", "demo_b", 0),
    "demo_b1_west": ("Demo Municipality B1 West", "municipality", "demo_b1", 6),
}
# email name: (role, area code; None is the whole country)
USERS = {
    "national": ("National Administrator", None),
    "province.a": ("Province Administrator", "demo_a"),
    "province.b": ("Province Administrator", "demo_b"),
    "district.a1": ("District Administrator", "demo_a1"),
    "district.a2": ("District Administrator", "demo_a2"),
    "municipality.north": ("Municipality Administrator", "demo_a1_north"),
    "municipality.south": ("Municipality Administrator", "demo_a1_south"),
    "ward.1": ("Data Viewer", "1"),
    "ward.2": ("Data Viewer", "2"),
}
STATUSES = ("normal", "mam", "sam")


def email(name: str) -> str:
    return f"demo.{name}@example.org"


def _add_record(db: Session, batch: ImportBatch, org: Organization, codes: list[str], children: int) -> None:
    uid, now = uuid.uuid4(), datetime.now(UTC)
    ward = int(org.code) if org.organization_type == "ward" else None
    submission = Submission(
        id=uuid.uuid4(),
        dataset_id=batch.dataset_id,
        organization_id=org.id,
        root_uuid=uid,
        kobo_uuid=uid,
        submission_time=now,
        consent="yes",
        program_date=date.today(),
        province_code=codes[0],
        district_code=codes[1],
        palika_code=codes[2],
        ward_no=ward,
        place=f"Synthetic place, {org.name}",
        content_hash="demo",
        first_batch_id=batch.id,
        last_batch_id=batch.id,
        raw={},
    )
    db.add(submission)
    db.flush()
    link = {"submission_id": submission.id, "organization_id": org.id, "raw": {}}
    for n in range(1, children + 1):
        status = STATUSES[n % 3]
        db.add(
            Child(
                child_sn=str(n),
                child_name=f"Synthetic child {n}, {org.name}",
                sex="female" if n % 2 else "male",
                age_months=6 * n,
                final_status=status,
                muac_status=status,
                **link,
            )
        )
    db.add(HealthWorker(position=1, hw_name=f"Synthetic worker, {org.name}", hw_post="fchv", **link))


def create_demo(db: Session) -> str:
    """Create everything in one transaction and return the password shared by the demo users."""
    if get_settings().environment == "production":
        raise SystemExit("Demo users cannot be created in production")
    if db.scalar(select(User.id).where(User.email.in_([email(n) for n in USERS])).limit(1)):
        raise SystemExit("The demo users already exist")
    root = db.scalars(
        select(Organization).where(Organization.organization_type == "national").order_by(Organization.created_at)
    ).first()
    if root is None:
        raise SystemExit("Run the seed command first")

    areas: dict[str | None, Organization] = {None: root}
    for code, (name, type_, parent, _) in AREAS.items():
        areas[code] = service.create(
            db, name=name, code=code, organization_type=type_, parent=areas[parent], aliases=[]
        )

    password = temporary_password()
    hashed = hash_password(password)
    roles = {r.name: r for r in db.scalars(select(Role))}
    users = [
        User(
            email=email(name),
            full_name=f"Demo {name.replace('.', ' ').title()}",
            password_hash=hashed,
            must_change_password=False,  # one shared password for every demo user
            roles=[roles[role]],
            organizations=[areas[code]],
        )
        for name, (role, code) in USERS.items()
    ]
    db.add_all(users)
    db.flush()
    for user in users:
        record(db, "user.created", None, target_type="user", target_id=user.id, source="demo command")

    batch = ImportBatch(
        id=uuid.uuid4(),
        dataset_id=get_dataset(db).id,
        file_name="demo data",
        file_size=0,
        checksum="demo",
        uploaded_by=users[0].id,
        status="completed",
        finished_at=datetime.now(UTC),
    )
    db.add(batch)
    db.flush()
    by_id = {o.id: o for o in areas.values()}
    for code, (*_, children) in AREAS.items():
        if children:
            _add_record(db, batch, areas[code], [by_id[i].code for i in areas[code].path[1:4]], children)
    db.commit()
    return password
