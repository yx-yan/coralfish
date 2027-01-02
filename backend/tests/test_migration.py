"""Schema migrations (Alembic, app/migrations) run at startup."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from conftest import Harness
from sqlalchemy import create_engine

from app import migrate, models  # noqa: F401
from app.db import Base, Database


def test_the_models_match_the_migrations(tmp_path: Path):
    """A model change without a migration fails here. Add one with scripts/new_migration.sh."""
    db = Database(tmp_path / "fresh.db")
    assert db.migrate(tmp_path / "fresh.db") == {"action": "created", "revision": migrate.head()}
    with db.engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    assert diff == [], f"models and migrations differ: {diff}"


def test_a_restart_changes_nothing_and_makes_no_backup(tmp_path: Path):
    path = tmp_path / "db.sqlite"
    Database(path).migrate(path)
    assert Database(path).migrate(path) == {"action": "none", "revision": migrate.head()}
    assert not (tmp_path / "backups").exists()


def legacy_database(path: Path) -> None:
    """A database as Coralfish made it before migrations: tables from create_all, no version table,
    and missing what was added later (here the repository columns and the jobs table)."""
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    engine.dispose()
    con = sqlite3.connect(path)
    for col in ("permissions", "repo_settings", "repo_path"):
        con.execute(f'ALTER TABLE projects DROP COLUMN "{col}"')
    con.execute("DROP TABLE jobs")
    con.execute(
        "INSERT INTO projects (id, name, description, mode, live_acknowledged, limits, created_at, updated_at) "
        "VALUES ('prj_old', 'Old thesis', '', 'subscription', 0, '{}', '2026-12-01', '2026-12-01')"
    )
    con.commit()
    con.close()


async def test_a_database_from_before_migrations_is_adopted_with_a_backup(tmp_path: Path):
    data = tmp_path / "data"
    data.mkdir()
    legacy_database(data / "coralfish.db")
    async with Harness(data) as h:
        db = h.ctx.settings.db_path
        assert migrate.current(h.ctx.db.engine) == migrate.head()
        cols = {r[1] for r in sqlite3.connect(db).execute("PRAGMA table_info(projects)")}
        assert {"permissions", "repo_settings", "repo_path"} <= cols
        tables = {r[0] for r in sqlite3.connect(db).execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "jobs" in tables
        projects = {p["id"]: p for p in await h.get("/api/projects")}
        assert projects["prj_old"]["name"] == "Old thesis"  # the data survived
        assert projects["prj_old"]["permissions"]["repo.read"]["level"] == "delegate"
        assert (await h.get("/api/projects/prj_old/jobs")) == []
    [copy] = list((data / "backups").glob("coralfish-*-before-migrations.db"))
    old = sqlite3.connect(copy)
    assert old.execute("SELECT name FROM projects WHERE id='prj_old'").fetchone() == ("Old thesis",)
    assert "jobs" not in {r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_only_the_latest_backups_are_kept(tmp_path: Path, monkeypatch):
    path = tmp_path / "coralfish.db"
    Database(path).migrate(path)
    stamps = iter(f"2026120{i}T000000Z" for i in range(1, 8))

    class FakeNow:
        @staticmethod
        def now(tz):
            class D:
                @staticmethod
                def strftime(_):
                    return next(stamps)

            return D

    monkeypatch.setattr(migrate, "datetime", FakeNow)
    for _ in range(7):
        migrate.backup(path, "0001")
    kept = sorted(p.name for p in (tmp_path / "backups").iterdir())
    assert len(kept) == migrate.KEEP_BACKUPS and kept[0].startswith("coralfish-20261203")


async def test_rebuilding_a_parent_table_never_cascades_to_its_children(tmp_path: Path):
    """Migration 0002 rebuilds `projects` (SQLite batch mode). With foreign keys on, dropping the old
    table would delete every agent, workflow and task of every project."""
    data = tmp_path / "data"
    async with Harness(data) as h:
        pid = await h.project_id()
        from conftest import start_goal

        await start_goal(h, pid)
        db = h.ctx.settings.db_path
    con = sqlite3.connect(db)
    before = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("agents", "workflows", "tasks")}
    assert all(before.values())
    con.execute("UPDATE alembic_version SET version_num='0001'")  # as if 0002 had not run yet
    con.commit()
    con.close()
    result = Database(db).migrate(db)
    assert result["action"] == "upgraded" and result["from"] == "0001"
    con = sqlite3.connect(db)
    after = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in before}
    assert after == before
    assert con.execute("PRAGMA foreign_keys").fetchone() == (0,)  # a fresh connection: default off
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []


def before_migrations(path: Path) -> None:
    """A database whose schema really is the baseline, with a saved workflow and no version table."""
    engine = create_engine(f"sqlite:///{path}")
    migrate._upgrade(engine, migrate.alembic_config(), target=migrate.BASELINE)
    engine.dispose()
    con = sqlite3.connect(path)
    con.execute("DROP TABLE alembic_version")
    con.execute(
        "INSERT INTO projects (id, name, description, mode, live_acknowledged, limits, created_at, updated_at) "
        "VALUES ('prj_old', 'Old thesis', '', 'mock', 0, '{}', '2026-12-01', '2026-12-01')"
    )
    cols = {r[1]: r for r in con.execute("PRAGMA table_info(workflows)")}
    row = {"id": "wf_old", "project_id": "prj_old", "goal": "Old goal", "status": "completed", "phase": "closed"}
    for name, (_, _, type_, notnull, default, _) in cols.items():
        if name not in row and notnull and default is None:
            row[name] = {"JSON": "{}", "DATETIME": "2026-12-01"}.get(type_, 0)
    marks = ", ".join("?" * len(row))
    con.execute(f"INSERT INTO workflows ({', '.join(row)}) VALUES ({marks})", list(row.values()))
    con.commit()
    con.close()


def test_an_old_database_gets_every_column_and_keeps_its_workflows(tmp_path: Path):
    path = tmp_path / "coralfish.db"
    before_migrations(path)
    db = Database(path)
    assert db.migrate(path)["action"] == "adopted"
    with db.engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    missing = [d for d in diff if isinstance(d, tuple) and d[0] == "add_column"]
    assert missing == []
    con = sqlite3.connect(path)
    assert con.execute("SELECT goal, autopilot_round FROM workflows").fetchall() == [("Old goal", 0)]


def test_a_database_already_missing_the_autopilot_round_is_repaired(tmp_path: Path):
    path = tmp_path / "coralfish.db"
    Database(path).migrate(path)
    con = sqlite3.connect(path)
    con.execute("ALTER TABLE workflows DROP COLUMN autopilot_round")
    con.execute("UPDATE alembic_version SET version_num='0009'")
    con.commit()
    con.close()
    assert Database(path).migrate(path)["action"] == "upgraded"
    cols = {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(workflows)")}
    assert "autopilot_round" in cols
