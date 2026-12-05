"""Alembic environment. ResearchOS runs migrations itself at startup (app/migrate.py), passing its own
connection; `alembic` on the command line (backend/alembic.ini) uses RESEARCHOS_DATA_DIR's database."""

from __future__ import annotations

from alembic import context
from sqlalchemy import create_engine

from app import models  # noqa: F401  (register every table)
from app.db import Base

config = context.config
target_metadata = Base.metadata


def run(connection) -> None:
    # SQLite cannot alter most column properties in place: batch mode copies the table instead.
    context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


connection = config.attributes.get("connection")
if connection is not None:
    run(connection)
else:
    from app.config import Settings

    engine = create_engine(f"sqlite:///{Settings().db_path}")
    with engine.connect() as conn:
        run(conn)
