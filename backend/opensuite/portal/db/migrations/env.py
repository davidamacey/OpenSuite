"""Alembic's environment: the models' metadata and the settings' database."""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import URL, create_engine, make_url
from sqlalchemy.pool import NullPool

from opensuite.portal.db.models import Base
from opensuite.portal.db.session import database_url
from opensuite.portal.settings import PortalSettings

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def _url() -> URL:
    """A URL set on the config (the tests do) wins over the settings."""
    given = config.get_main_option("sqlalchemy.url")
    return make_url(given) if given else database_url(PortalSettings())


def run_offline() -> None:
    """Write the SQL without connecting (``--sql``)."""
    context.configure(url=_url(), target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    """Apply to the database."""
    engine = create_engine(_url(), poolclass=NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_offline()
else:
    run_online()
