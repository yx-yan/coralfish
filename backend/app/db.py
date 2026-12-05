"""SQLite persistence. SQLite is the single source of truth for workflow state."""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

log = logging.getLogger("coralfish.db")
# Legacy database filename before the rename to Coralfish.
LEGACY_DB_NAME = "researchos.db"


def adopt_legacy_db(path: Path) -> bool:
    """Rename a legacy `researchos.db` (and its WAL/SHM sidecars) to `coralfish.db` before opening."""
    if path.name != "coralfish.db" or path.exists():
        return False
    old = path.with_name(LEGACY_DB_NAME)
    if not old.exists():
        return False
    os.rename(old, path)
    for suffix in ("-wal", "-shm"):
        old_side = Path(f"{old}{suffix}")
        new_side = Path(f"{path}{suffix}")
        if old_side.exists() and not new_side.exists():
            os.rename(old_side, new_side)
    log.info("Renamed legacy database %s to %s", old, path)
    return True


class Base(DeclarativeBase):
    pass


class Database:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        adopt_legacy_db(path)
        self.engine: Engine = create_engine(
            f"sqlite:///{path}",
            connect_args={"check_same_thread": False},
        )
        event.listen(self.engine, "connect", _sqlite_pragmas)
        self._factory = sessionmaker(self.engine, expire_on_commit=False)

    def migrate(self, path: Path) -> dict:
        """Bring the schema up to date with Alembic (see app/migrate.py)."""
        from app.migrate import migrate

        return migrate(self.engine, path)

    @contextmanager
    def session(self) -> Iterator[Session]:
        s = self._factory()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    def dispose(self) -> None:
        self.engine.dispose()


def _sqlite_pragmas(dbapi_conn, _record) -> None:
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA busy_timeout=5000")
    cur.close()
