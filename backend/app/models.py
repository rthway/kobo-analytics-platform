import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.db import Base

ORG_TYPES = ("national", "province", "district", "municipality", "ward")


def pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def updated() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


TS = DateTime(timezone=True)

role_permissions = Table(
    "role_permissions",
    Base.metadata,
    Column("role_id", ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
    Column("permission_code", ForeignKey("permissions.code", ondelete="CASCADE"), primary_key=True),
)
user_roles = Table(
    "user_roles",
    Base.metadata,
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("role_id", ForeignKey("roles.id", ondelete="RESTRICT"), primary_key=True),
)
user_organization_assignments = Table(
    "user_organization_assignments",
    Base.metadata,
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("organization_id", ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True),
)


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(200))
    code: Mapped[str] = mapped_column(String(100))
    organization_type: Mapped[str] = mapped_column(String(20))
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id", ondelete="RESTRICT"))
    # Root-first ids including this row. Subtree test: path && ARRAY[scope ids].
    path: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)))
    aliases: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}", default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()
    __table_args__ = (
        CheckConstraint(
            "organization_type IN ('national','province','district','municipality','ward')", name="ck_org_type"
        ),
        CheckConstraint("(parent_id IS NULL) = (organization_type = 'national')", name="ck_org_root"),
        UniqueConstraint("parent_id", "code", name="uq_org_parent_code", postgresql_nulls_not_distinct=True),
        Index("ix_org_path", "path", postgresql_using="gin"),
    )


class Permission(Base):
    __tablename__ = "permissions"
    code: Mapped[str] = mapped_column(String(50), primary_key=True)
    description: Mapped[str] = mapped_column(String(200))


class Role(Base):
    __tablename__ = "roles"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str] = mapped_column(String(300), default="")
    is_system: Mapped[bool] = mapped_column(Boolean, default=False)
    permissions: Mapped[list[Permission]] = relationship(secondary=role_permissions, lazy="selectin")


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = pk()
    email: Mapped[str] = mapped_column(String(254), unique=True)  # stored lower-case
    full_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(Text)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(TS)
    last_login_at: Mapped[datetime | None] = mapped_column(TS)
    mfa_secret: Mapped[str | None] = mapped_column(Text)  # encrypted
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    mfa_last_counter: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()
    roles: Mapped[list[Role]] = relationship(secondary=user_roles, lazy="selectin")
    organizations: Mapped[list[Organization]] = relationship(secondary=user_organization_assignments, lazy="selectin")


class UserSession(Base):
    __tablename__ = "user_sessions"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    previous_token_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    ip_address: Mapped[str | None] = mapped_column(String(45))
    user_agent: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = created()
    last_used_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(TS)
    revoked_at: Mapped[datetime | None] = mapped_column(TS)


class Dataset(Base):
    __tablename__ = "datasets"
    id: Mapped[uuid.UUID] = pk()
    code: Mapped[str] = mapped_column(String(100), unique=True)
    name: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = created()


class DatasetField(Base):
    __tablename__ = "dataset_fields"
    id: Mapped[uuid.UUID] = pk()
    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"))
    sheet: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(200))
    mapped_to: Mapped[str | None] = mapped_column(String(100))  # null: kept only in raw
    is_required: Mapped[bool] = mapped_column(Boolean, default=False)
    is_sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    first_seen_batch_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("import_batches.id", ondelete="SET NULL"))
    __table_args__ = (UniqueConstraint("dataset_id", "sheet", "name"),)


class ImportBatch(Base):
    __tablename__ = "import_batches"
    id: Mapped[uuid.UUID] = pk()
    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id"))
    file_name: Mapped[str] = mapped_column(String(300))
    file_size: Mapped[int] = mapped_column(BigInteger)
    checksum: Mapped[str] = mapped_column(String(64), index=True)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), index=True)
    mode: Mapped[str | None] = mapped_column(String(20))
    create_missing_organizations: Mapped[bool] = mapped_column(Boolean, default=False)
    source_exported_at: Mapped[datetime | None] = mapped_column(TS)
    layout: Mapped[dict | None] = mapped_column(JSONB)  # sheets, columns and suggested matches; no cell values
    field_mapping: Mapped[dict | None] = mapped_column(JSONB)  # the matches a person confirmed
    preview: Mapped[dict | None] = mapped_column(JSONB)
    total_records: Mapped[int] = mapped_column(Integer, default=0)
    inserted_records: Mapped[int] = mapped_column(Integer, default=0)
    updated_records: Mapped[int] = mapped_column(Integer, default=0)
    skipped_records: Mapped[int] = mapped_column(Integer, default=0)
    failed_records: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()
    finished_at: Mapped[datetime | None] = mapped_column(TS)
    __table_args__ = (
        CheckConstraint(
            "status IN ('analyzing','matching','ready','queued','importing','completed','failed','cancelled')",
            name="ck_batch_status",
        ),
        # The same file cannot be processed twice at once.
        Index(
            "uq_batch_active_checksum",
            "checksum",
            unique=True,
            postgresql_where=text("status IN ('analyzing','matching','ready','queued','importing')"),
        ),
    )


class ImportError_(Base):
    __tablename__ = "import_errors"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    batch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("import_batches.id", ondelete="CASCADE"), index=True)
    sheet: Mapped[str] = mapped_column(String(100))
    row_number: Mapped[int] = mapped_column(Integer)  # position in the file, for finding the row only
    field: Mapped[str | None] = mapped_column(String(200))
    severity: Mapped[str] = mapped_column(String(10))  # error | conflict | warning
    code: Mapped[str] = mapped_column(String(50))
    message: Mapped[str] = mapped_column(Text)


class Submission(Base):
    __tablename__ = "submissions"
    id: Mapped[uuid.UUID] = pk()
    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id"))
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="RESTRICT"))
    root_uuid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))  # survives edits in Kobo
    kobo_uuid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))  # changes on every edit
    kobo_id: Mapped[int | None] = mapped_column(BigInteger)
    submission_time: Mapped[datetime] = mapped_column(TS)
    started_at: Mapped[datetime | None] = mapped_column(TS)
    ended_at: Mapped[datetime | None] = mapped_column(TS)
    consent: Mapped[str | None] = mapped_column(String(50))
    program_date: Mapped[date | None] = mapped_column(Date)
    province_code: Mapped[str] = mapped_column(String(100))
    district_code: Mapped[str] = mapped_column(String(100))
    palika_code: Mapped[str] = mapped_column(String(100))
    ward_no: Mapped[int | None] = mapped_column(Integer)
    place: Mapped[str | None] = mapped_column(Text)
    gps_latitude: Mapped[float | None] = mapped_column(Numeric(10, 7))
    gps_longitude: Mapped[float | None] = mapped_column(Numeric(10, 7))
    gps_altitude: Mapped[float | None] = mapped_column(Numeric(8, 2))
    gps_precision: Mapped[float | None] = mapped_column(Numeric(10, 2))
    validation_status: Mapped[str | None] = mapped_column(String(100))
    kobo_status: Mapped[str | None] = mapped_column(String(100))
    submitted_by: Mapped[str | None] = mapped_column(String(200))
    form_version: Mapped[str | None] = mapped_column(String(100))
    content_hash: Mapped[str] = mapped_column(String(64))
    source_exported_at: Mapped[datetime | None] = mapped_column(TS)
    first_batch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("import_batches.id"))
    last_batch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("import_batches.id"))
    raw: Mapped[dict] = mapped_column(JSONB)  # original cell values, untouched
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()
    __table_args__ = (
        UniqueConstraint("dataset_id", "root_uuid", name="uq_submission_root"),
        UniqueConstraint("dataset_id", "kobo_uuid", name="uq_submission_kobo_uuid"),
        UniqueConstraint("id", "organization_id", name="uq_submission_org"),
        Index("ix_submission_org_date", "organization_id", "program_date"),
        Index("ix_submission_date", "program_date"),
    )


class Child(Base):
    __tablename__ = "children"
    id: Mapped[uuid.UUID] = pk()
    submission_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))  # follows the submission
    child_sn: Mapped[str] = mapped_column(String(50))
    child_name: Mapped[str | None] = mapped_column(Text)
    caste: Mapped[str | None] = mapped_column(String(100))
    disability: Mapped[str | None] = mapped_column(String(100))
    sex: Mapped[str | None] = mapped_column(String(50))
    dob: Mapped[date | None] = mapped_column(Date)
    age_months: Mapped[int | None] = mapped_column(Integer)
    measured_before: Mapped[str | None] = mapped_column(String(50))
    previous_status: Mapped[str | None] = mapped_column(String(100))
    muac_mm: Mapped[Decimal | None] = mapped_column(Numeric(6, 1))
    muac_status: Mapped[str | None] = mapped_column(String(100))
    method: Mapped[str | None] = mapped_column(String(50))
    height_cm: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    height_corrected_cm: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    zscore: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    wfh_status: Mapped[str | None] = mapped_column(String(100))
    oedema: Mapped[str | None] = mapped_column(String(100))
    final_status: Mapped[str | None] = mapped_column(String(100))
    guardian_mobile: Mapped[str | None] = mapped_column(String(50))
    quality_flags: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    raw: Mapped[dict] = mapped_column(JSONB)
    __table_args__ = (
        ForeignKeyConstraint(
            ["submission_id", "organization_id"],
            ["submissions.id", "submissions.organization_id"],
            ondelete="CASCADE",
            onupdate="CASCADE",
            name="fk_child_submission",
        ),
        UniqueConstraint("submission_id", "child_sn", name="uq_child_sn"),
        Index("ix_child_org_status", "organization_id", "final_status"),
        Index("ix_child_flags", "quality_flags", postgresql_using="gin"),
    )


class HealthWorker(Base):
    __tablename__ = "health_workers"
    id: Mapped[uuid.UUID] = pk()
    submission_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    position: Mapped[int] = mapped_column(Integer)  # order inside its submission
    hw_name: Mapped[str | None] = mapped_column(Text)
    hw_post: Mapped[str | None] = mapped_column(String(100))
    hw_mobile: Mapped[str | None] = mapped_column(String(50))
    raw: Mapped[dict] = mapped_column(JSONB)
    __table_args__ = (
        ForeignKeyConstraint(
            ["submission_id", "organization_id"],
            ["submissions.id", "submissions.organization_id"],
            ondelete="CASCADE",
            onupdate="CASCADE",
            name="fk_worker_submission",
        ),
        UniqueConstraint("submission_id", "position", name="uq_worker_position"),
        Index("ix_worker_org", "organization_id"),
    )


class SubmissionRevision(Base):
    """The complete previous state of a submission, written before every update."""

    __tablename__ = "submission_revisions"
    id: Mapped[uuid.UUID] = pk()
    submission_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("submissions.id"), index=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    replaced_by_batch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("import_batches.id"))
    snapshot: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = created()


class ExportJob(Base):
    __tablename__ = "export_jobs"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    entity: Mapped[str] = mapped_column(String(50))
    file_format: Mapped[str] = mapped_column(String(10))
    filters: Mapped[dict] = mapped_column(JSONB)
    columns: Mapped[list[str]] = mapped_column(ARRAY(Text))
    scope: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)))
    includes_pii: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="queued")
    row_count: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created()
    finished_at: Mapped[datetime | None] = mapped_column(TS)
    expires_at: Mapped[datetime | None] = mapped_column(TS)


class AuditLog(Base):
    """Append-only: a database trigger rejects UPDATE, DELETE and TRUNCATE."""

    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    user_email: Mapped[str | None] = mapped_column(String(254))
    action: Mapped[str] = mapped_column(String(60), index=True)
    target_type: Mapped[str | None] = mapped_column(String(50))
    target_id: Mapped[str | None] = mapped_column(String(100))
    ip_address: Mapped[str | None] = mapped_column(String(45))
    details: Mapped[dict] = mapped_column(JSONB, default=dict)


class ApplicationSetting(Base):
    __tablename__ = "application_settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = updated()
