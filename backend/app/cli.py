"""Administrative commands: python -m app.cli seed | create-admin <email> <full name> | create-demo | worker-health"""

import argparse
import json
import socket
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import record
from app.auth.permissions import PERMISSIONS, ROLES
from app.common.db import system_session
from app.common.security import hash_password, temporary_password
from app.demo import AREAS, USERS, create_demo, email
from app.models import Dataset, Organization, Permission, Role, User
from app.organizations import service
from app.worker import alive_workers


def seed(db: Session) -> None:
    """Idempotent. Adds what is missing and refreshes built-in roles; never removes anything."""
    data = json.loads((Path(__file__).parent / "seed.json").read_text(encoding="utf-8"))
    for code, description in PERMISSIONS.items():
        db.merge(Permission(code=code, description=description))
    db.flush()
    for name, (description, codes) in ROLES.items():
        role = db.scalar(select(Role).where(Role.name == name)) or Role(name=name, is_system=True)
        role.description = description
        role.permissions = list(db.scalars(select(Permission).where(Permission.code.in_(codes))))
        db.add(role)
    if not db.scalar(select(Dataset).where(Dataset.code == data["dataset"]["code"])):
        db.add(Dataset(**data["dataset"]))
    # The hierarchy belongs to administrators once it exists.
    if not db.scalar(select(Organization.id).limit(1)):

        def add(node: dict, parent: Organization | None) -> None:
            org = service.create(
                db, name=node["name"], code=node["code"], organization_type=node["type"], parent=parent, aliases=[]
            )
            for child in node.get("children", []):
                add(child, org)

        add(data["organizations"], None)
    db.commit()


def create_admin(db: Session, email: str, full_name: str) -> str:
    password = temporary_password()
    root = db.scalars(
        select(Organization).where(Organization.organization_type == "national").order_by(Organization.created_at)
    ).first()
    role = db.scalars(select(Role).where(Role.name == "Super Administrator")).one()
    if root is None:
        raise SystemExit("Run the seed command first")
    user = User(
        email=email.lower(),
        full_name=full_name,
        password_hash=hash_password(password),
        roles=[role],
        organizations=[root],
    )
    db.add(user)
    db.flush()
    record(db, "user.created", None, target_type="user", target_id=user.id, source="command line")
    db.commit()
    return password


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed")
    admin = commands.add_parser("create-admin")
    admin.add_argument("email")
    admin.add_argument("full_name")
    commands.add_parser("create-demo", help="demo areas, records and one user per level; not for production")
    commands.add_parser("worker-health", help="exit 1 unless the worker on this host is consuming jobs")
    args = parser.parse_args()
    if args.command == "worker-health":
        raise SystemExit(socket.gethostname() not in alive_workers())
    with system_session() as db:
        if args.command == "seed":
            seed(db)
            print("Seed data is up to date")
        elif args.command == "create-demo":
            password = create_demo(db)
            for name, (role, code) in USERS.items():
                print(f"{email(name):36}{role:28}{AREAS[code][0] if code else 'Whole country'}")
            print("Password for all of them:", password)
        else:
            print("Temporary password (change it at first sign-in):", create_admin(db, args.email, args.full_name))


if __name__ == "__main__":
    main()
