"""Use Neon's direct connection for migrations, independently of the bot."""

from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from andy.postgres.models import Base
from andy.postgres.session import database_url


def include_name(name, type_, parent_names):
    # Ignore unrelated tables when autogenerating revisions on a shared database.
    if type_ == "table":
        return f"public.{name}" in Base.metadata.tables
    return True


options = {
    "target_metadata": Base.metadata,
    "version_table_schema": "public",
    "include_name": include_name,
    "compare_type": True,
}

if context.is_offline_mode():
    context.configure(url="postgresql+psycopg://", literal_binds=True, **options)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(database_url(direct=True), poolclass=NullPool, hide_parameters=True)
    with engine.connect() as connection:
        context.configure(connection=connection, **options)
        with context.begin_transaction():
            context.run_migrations()
