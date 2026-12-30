import app.models  # noqa: F401  (registers tables)
from alembic import context
from app.common.config import get_settings
from app.common.db import Base
from sqlalchemy import create_engine, pool

settings = get_settings()
engine = create_engine(settings.migration_database_url or settings.database_url, poolclass=pool.NullPool)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()
