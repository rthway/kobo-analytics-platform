"""confirm field matches before an import"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _statuses(active: str) -> None:
    op.drop_constraint("ck_batch_status", "import_batches", type_="check")
    op.create_check_constraint(
        "ck_batch_status", "import_batches", f"status IN ({active},'completed','failed','cancelled')"
    )
    op.drop_index("uq_batch_active_checksum", "import_batches")
    op.create_index(
        "uq_batch_active_checksum",
        "import_batches",
        ["checksum"],
        unique=True,
        postgresql_where=sa.text(f"status IN ({active})"),
    )


def upgrade() -> None:
    op.add_column("import_batches", sa.Column("layout", postgresql.JSONB(), nullable=True))
    op.add_column("import_batches", sa.Column("field_mapping", postgresql.JSONB(), nullable=True))
    _statuses("'analyzing','matching','ready','queued','importing'")


def downgrade() -> None:
    op.execute("UPDATE import_batches SET status = 'cancelled' WHERE status = 'matching'")
    _statuses("'analyzing','ready','queued','importing'")
    op.drop_column("import_batches", "field_mapping")
    op.drop_column("import_batches", "layout")
