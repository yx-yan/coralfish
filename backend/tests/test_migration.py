"""Columns added after a database was created must be added by the forward migration."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from conftest import Harness

from app.db import Base


def test_every_column_can_be_added_to_an_existing_database():
    """The minimal migration only adds nullable columns, so every column outside the original v0.1
    schema must be nullable. A NOT NULL column added later breaks existing databases silently."""
    original = {
        "projects": {"id", "name", "description", "mode", "live_acknowledged", "limits", "created_at", "updated_at"},
    }
    for table, cols in original.items():
        for col in Base.metadata.tables[table].columns:
            if col.name not in cols:
                assert col.nullable, f"{table}.{col.name} must be nullable to be added to existing databases"


async def test_an_old_database_gains_the_new_project_columns(tmp_path: Path):
    async with Harness(tmp_path / "data") as h:
        db = h.ctx.settings.db_path
    con = sqlite3.connect(db)
    for col in ("permissions", "repo_settings", "repo_path"):
        con.execute(f'ALTER TABLE projects DROP COLUMN "{col}"')
    con.commit()
    con.close()
    async with Harness(tmp_path / "data") as h:
        cols = {r[1] for r in sqlite3.connect(db).execute("PRAGMA table_info(projects)")}
        assert {"permissions", "repo_settings", "repo_path"} <= cols
        r = await h.client.post("/api/projects", json={"name": "after upgrade"})
        assert r.status_code == 201, r.text
        assert r.json()["permissions"]["repo.read"]["level"] == "delegate"
        assert r.json()["repo_settings"] == {}
        projects = await h.get("/api/projects")
        assert len(projects) >= 2
