"""Database migrations at startup (Alembic, `app/migrations`).

- A new database is created by running every migration.
- A database made before migrations existed has no `alembic_version` table: it is first brought to
  the baseline schema the old way (create missing tables, add missing nullable columns), stamped with
  the baseline revision, then upgraded.
- Before any migration touches an existing database, a copy is made with SQLite's backup API in
  `<data>/backups/` (the latest few are kept).
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

log = logging.getLogger("coralfish.migrate")

BASELINE = "0001"
KEEP_BACKUPS = 5
MIGRATIONS = Path(__file__).parent / "migrations"
_HEAD: str | None = None


def alembic_config() -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    return cfg


def head() -> str:
    global _HEAD
    if _HEAD is None:
        _HEAD = ScriptDirectory.from_config(alembic_config()).get_current_head()
    assert _HEAD is not None
    return _HEAD


def current(engine: Engine) -> str | None:
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def _upgrade(engine: Engine, cfg: Config, target: str = "head", stamp: str | None = None) -> None:
    """Run migrations with foreign keys off. SQLite changes a column by rebuilding its table, and
    dropping the old `projects` table with foreign keys on would cascade-delete every agent, workflow
    and task. The pragma only takes effect outside a transaction, so it is set before one begins, and
    the result is checked before the transaction commits."""
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.commit()  # end SQLAlchemy's autobegun transaction; the pragma needs none open
        if conn.exec_driver_sql("PRAGMA foreign_keys").scalar() != 0:
            raise RuntimeError("Could not turn foreign keys off for the migration; nothing was changed.")
        conn.commit()
        try:
            with conn.begin():
                cfg.attributes["connection"] = conn
                if stamp:
                    command.stamp(cfg, stamp)
                command.upgrade(cfg, target)
                broken = conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
                if broken:
                    raise RuntimeError(f"Migration left {len(broken)} broken foreign key(s); nothing was changed.")
        finally:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
            conn.commit()


def backup(db_path: Path, label: str) -> Path:
    """A consistent copy of the database (WAL included), then prune older copies."""
    folder = db_path.parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = folder / f"{db_path.stem}-{stamp}-before-{label}.db"
    src, dst = sqlite3.connect(db_path), sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    for old in sorted(folder.glob(f"{db_path.stem}-*-before-*.db"))[:-KEEP_BACKUPS]:
        old.unlink(missing_ok=True)
    return target


def _legacy_fixup(engine: Engine) -> None:
    """The pre-Alembic forward fix-up: create missing tables, add missing nullable columns."""
    from app import models  # noqa: F401
    from app.db import Base

    Base.metadata.create_all(engine)
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            existing = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name not in existing and col.nullable:
                    conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {col.type.compile()}'))


def migrate(engine: Engine, db_path: Path) -> dict[str, Any]:
    """Bring the database to the latest schema. Returns what was done, for the log."""
    target = head()
    with engine.connect() as conn:
        try:
            if conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar() == target:
                return {"action": "none", "revision": target}
        except Exception:  # noqa: BLE001 - table does not exist yet
            pass
    cfg = alembic_config()
    tables = set(inspect(engine).get_table_names()) - {"alembic_version"}
    if not tables:
        _upgrade(engine, cfg)
        return {"action": "created", "revision": target}
    rev = current(engine)
    if rev == target:
        return {"action": "none", "revision": target}
    copy = backup(db_path, rev or "migrations")
    if rev is None:
        _legacy_fixup(engine)
        _upgrade(engine, cfg, stamp=BASELINE)
        action = "adopted"
    else:
        _upgrade(engine, cfg)
        action = "upgraded"
    log.info("database %s from %s to %s; backup at %s", action, rev or "before migrations", target, copy)
    return {"action": action, "from": rev, "revision": target, "backup": str(copy)}
