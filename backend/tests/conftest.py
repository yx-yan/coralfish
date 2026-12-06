from __future__ import annotations

import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parent))  # lets tests import the `fakes` package

from app.config import Settings
from app.main import create_app


def make_settings(data_dir: Path, **extra: str) -> Settings:
    env = {
        "CORALFISH_DATA_DIR": str(data_dir),
        # Never the owner's ~/Coralfish; a sibling of the data folder (project folders may not be inside it).
        "CORALFISH_PROJECTS_DIR": str(data_dir.parent / f"{data_dir.name}-projects"),
        "CORALFISH_MOCK_DELAY_MS": "0",
        "CORALFISH_RETRY_BACKOFF_S": "0",
        "CORALFISH_FRONTEND_DIST": str(data_dir / "no-frontend"),
        # Tests never start a real vendor CLI: every CLI path points nowhere unless a test overrides it.
        "CORALFISH_CLAUDE_BIN": str(data_dir / "no-cli" / "claude"),
        "CORALFISH_CODEX_BIN": str(data_dir / "no-cli" / "codex"),
        "CORALFISH_GEMINI_BIN": str(data_dir / "no-cli" / "gemini"),
        "CORALFISH_ANTIGRAVITY_BIN": str(data_dir / "no-cli" / "agy"),
        **extra,
    }
    return Settings(_env_file=None, **env)


class Harness:
    """Runs the real app in-process. `idle()` waits for background workflow steps to finish."""

    def __init__(self, data_dir: Path, **extra: str):
        self.data_dir = data_dir
        self.app = create_app(make_settings(data_dir, **extra))
        self.ctx = self.app.state.ctx
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://testserver")

    async def __aenter__(self) -> Harness:
        await self.ctx.startup()
        return self

    async def __aexit__(self, *exc) -> None:
        await self.client.aclose()
        await self.ctx.shutdown()

    async def idle(self) -> None:
        await self.ctx.engine.idle(timeout=20)

    async def project_id(self) -> str:
        r = await self.client.get("/api/projects")
        return r.json()[0]["id"]

    async def get(self, url: str):
        r = await self.client.get(url)
        assert r.status_code == 200, r.text
        return r.json()

    async def post(self, url: str, json=None, status: int | None = None):
        r = await self.client.post(url, json=json)
        if status is not None:
            assert r.status_code == status, r.text
        return r


@pytest.fixture
async def h(tmp_path: Path):
    async with Harness(tmp_path) as harness:
        yield harness


async def start_goal(h: Harness, pid: str, goal: str | None = None) -> str:
    from app.agents import DEMO_GOAL

    r = await h.post(f"/api/projects/{pid}/messages", {"content": goal or DEMO_GOAL, "mode": "goal"}, 201)
    await h.idle()
    return r.json()["workflow"]["id"]


async def pending(h: Harness, pid: str) -> list[dict]:
    return await h.get(f"/api/projects/{pid}/approvals?status=pending")


async def decide(h: Harness, pid: str, apid: str, decision: str, note: str = "", status: int = 200):
    r = await h.post(f"/api/projects/{pid}/approvals/{apid}/decision", {"decision": decision, "note": note}, status)
    await h.idle()
    return r


def script_plan(monkeypatch, plans) -> list[dict]:
    """Make the Mock Manager reply with these plans, one per planning call (the last repeats). Returns
    the metadata each planning call received, for checks on what the Manager was offered."""
    import json

    from app.providers import mock

    seen: list[dict] = []

    def fake(meta):
        seen.append(meta)
        plan = plans[min(len(seen), len(plans)) - 1]
        return "Plan." + "\n\n```json\n" + json.dumps(plan(meta) if callable(plan) else plan) + "\n```\n"

    monkeypatch.setattr(mock, "_plan", fake)
    return seen
