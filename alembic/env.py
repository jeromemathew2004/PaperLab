"""Alembic environment.

The connection URL comes from :class:`core.db.session.DatabaseSettings` (i.e.
the ``DATABASE_URL`` environment variable) rather than from ``alembic.ini``, so
migrations, the application, and the test suite can never drift onto different
databases. ``alembic.ini`` therefore holds no credentials.
"""

from __future__ import annotations

from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool

from alembic import context
from core.db.models import Base
from core.db.session import DatabaseSettings

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Unconditional, and deliberately so: this overrides any `sqlalchemy.url` from
# alembic.ini *or* from a caller's `config.set_main_option`, which is what makes
# "migrations cannot target a different database than the app" a guarantee
# rather than a convention. Callers driving Alembic programmatically (the
# integration-test fixture) must therefore set DATABASE_URL, not the option.
config.set_main_option("sqlalchemy.url", DatabaseSettings().database_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Emit SQL without connecting (``alembic upgrade --sql``)."""
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations against a live connection."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # Without this a changed column type autogenerates as a no-op.
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
