"""Permission ceiling and task grants (ADR 0008, step 2)."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import Harness, pending, start_goal
from test_repo import make_repo

from app import permissions as P


@pytest.fixture
def repo_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base = tmp_path_factory.mktemp("repos")
    root = make_repo(base / "thesis", base / "outside")
    (root / "reports").mkdir()
    (root / "reports" / "summary.md").write_text("PPO loses on validation.\n")
    return root


# ---- the rules -----------------------------------------------------------------------------------
def test_ceiling_defaults_and_validation():
    ceil = P.ceiling({})
    assert ceil["repo.read"] == {"level": "delegate", "scope": ["**"]}
    assert ceil["network"]["level"] == "off" and ceil["repo.write"]["level"] == "ask"
    ok = P.validate_ceiling({"repo.read": {"level": "ask", "scope": ["src/**", "reports/*.md"]}})
    assert ok["repo.read"]["scope"] == ["src/**", "reports/*.md"]
    for bad in (
        {"network": {"level": "delegate"}},  # above what the code supports
        {"shell": {"level": "off"}},  # unknown capability
        {"repo.read": {"level": "sometimes"}},
        {"repo.read": {"level": "delegate", "scope": ["/etc/**"]}},
        {"repo.read": {"level": "delegate", "scope": ["src/../../x"]}},
        {"repo.read": {"level": "delegate", "scope": "src/**"}},
    ):
        with pytest.raises(P.PermissionConfigError):
            P.validate_ceiling(bad)


def test_requests_are_granted_sent_to_the_human_or_refused():
    ceil = P.ceiling({"repo.read": {"level": "delegate", "scope": ["src/**"]}})
    assert P.evaluate_request(ceil, "repo.read", ["src/pkg/**"])[0] == "grant"
    assert P.evaluate_request(ceil, "repo.read", [])[0] == "grant"  # the whole delegated scope
    assert P.evaluate_request(ceil, "repo.read", ["reports/**"])[0] == "ask"
    assert P.evaluate_request(ceil, "repo.read", ["**"])[0] == "ask"  # wider than src/**
    assert P.evaluate_request(ceil, "repo.write", ["src/**"])[0] == "ask"  # default ceiling: ask
    assert P.evaluate_request(ceil, "repo.write", [])[0] == "refuse"  # writes need explicit paths
    # experiment.run at `ask` is decided per run, so the plan grants the command names without asking.
    assert P.evaluate_request(ceil, "experiment.run", ["train"])[0] == "grant"
    off = P.ceiling({"experiment.run": {"level": "off", "scope": ["*"]}})
    assert P.evaluate_request(off, "experiment.run", ["train"])[0] == "refuse"
    narrow = P.ceiling({"experiment.run": {"level": "ask", "scope": ["smoke"]}})
    assert P.evaluate_request(narrow, "experiment.run", ["train"])[0] == "ask"  # beyond the ceiling's names
    assert P.evaluate_request(ceil, "network", [])[0] == "refuse"
    assert P.evaluate_request(ceil, "sudo", [])[0] == "refuse"
    assert P.evaluate_request(ceil, "repo.read", ["../x"])[0] == "refuse"
    asked = P.ceiling({"repo.read": {"level": "ask", "scope": ["**"]}})
    assert P.evaluate_request(asked, "repo.read", ["src/**"])[0] == "ask"
    off = P.ceiling({"repo.read": {"level": "off", "scope": ["**"]}})
    assert P.evaluate_request(off, "repo.read", ["src/**"])[0] == "refuse"


def test_mixed_requests_are_split_so_only_the_excess_reaches_the_human():
    ceil = P.ceiling({"repo.read": {"level": "delegate", "scope": ["src/**"]}})
    parts = P.split_request(ceil, "repo.read", ["src/rl/**", "configs/rl/**", "src/sim/**"])
    assert [(v, s) for v, s, _ in parts] == [("grant", ["src/rl/**", "src/sim/**"]), ("ask", ["configs/rl/**"])]
    assert [v for v, _, _ in P.split_request(ceil, "repo.read", ["reports/**"])] == ["ask"]
    assert [v for v, _, _ in P.split_request(ceil, "repo.read", ["src/a/**"])] == ["grant"]
    asked = P.ceiling({"repo.read": {"level": "ask", "scope": ["**"]}})
    assert [(v, s) for v, s, _ in P.split_request(asked, "repo.read", ["src/**", "x/**"])] == [
        ("ask", ["src/**", "x/**"])
    ]


def test_use_time_check_follows_the_current_ceiling():
    delegated = [{"capability": "repo.read", "scope": ["src/**"], "status": "granted", "source": "manager"}]
    human = [{"capability": "repo.read", "scope": ["reports/**"], "status": "granted", "source": "human"}]
    wide = P.ceiling({"repo.read": {"level": "delegate", "scope": ["**"]}})
    narrow = P.ceiling({"repo.read": {"level": "delegate", "scope": ["src/pkg/**"]}})
    off = P.ceiling({"repo.read": {"level": "off", "scope": ["**"]}})

    ok = P.path_checker(delegated, wide, "repo.read")
    assert ok and ok("src/a.py") and not ok("reports/r.md")
    # Lowering the ceiling narrows a delegated grant at once.
    ok = P.path_checker(delegated, narrow, "repo.read")
    assert ok and ok("src/pkg/m.py") and not ok("src/a.py")
    # A grant the human approved may go beyond the ceiling's scope...
    ok = P.path_checker(human, narrow, "repo.read")
    assert ok and ok("reports/r.md")
    # ...but never past "off".
    assert P.path_checker(human, off, "repo.read") is None
    # Pending or refused grants give nothing; tasks planned before grants get the defaults.
    assert P.path_checker([{**delegated[0], "status": "pending"}], wide, "repo.read") is None
    legacy = P.path_checker(None, wide, "repo.read")
    assert legacy and legacy("anything.md")


# ---- API -----------------------------------------------------------------------------------------
async def test_ceiling_api(h: Harness):
    pid = await h.project_id()
    project = (await h.client.get(f"/api/projects/{pid}")).json()
    assert project["permissions"]["repo.read"]["level"] == "delegate"
    caps = {c["name"]: c for c in (await h.get("/api/settings"))["capabilities"]}
    assert caps["repo.read"]["available"] and caps["network"]["levels"] == ["off"]
    r = await h.client.patch(
        f"/api/projects/{pid}", json={"permissions": {"repo.read": {"level": "ask", "scope": ["src/**"]}}}
    )
    assert r.status_code == 200 and r.json()["permissions"]["repo.read"] == {"level": "ask", "scope": ["src/**"]}
    r = await h.client.patch(f"/api/projects/{pid}", json={"permissions": {"network": {"level": "delegate"}}})
    assert r.status_code == 400
    activity = await h.get(f"/api/projects/{pid}/activity")
    assert any(e["type"] == "permissions.updated" for e in activity)


# ---- a workflow ----------------------------------------------------------------------------------
def scripted(h: Harness, plan, task_script):
    """Replace plan and execute_task calls; other purposes use the Mock provider."""
    from app.models import Message

    original = h.ctx.engine._call
    seen: dict[str, list[str]] = {}

    async def fake(**kw):
        if kw["purpose"] not in ("plan", "execute_task"):
            return await original(**kw)
        if kw["purpose"] == "plan":
            result = plan
        else:
            prompts_so_far = seen.setdefault(kw["task_id"], [])
            prompts_so_far.append(kw["prompt"])
            result = task_script(kw["prompt"], len(prompts_so_far))
        with h.ctx.tx() as s:
            m = Message(
                project_id=kw["project_id"],
                workflow_id=kw["workflow_id"],
                task_id=kw.get("task_id"),
                author_type="agent",
                agent_id=kw["agent_id"],
                kind=kw["kind"],
                content="ok",
            )
            s.add(m)
            s.flush()
            return "ok", result, m.id

    h.ctx.engine._call = fake  # type: ignore[method-assign]
    return seen


async def test_grants_beyond_the_ceiling_wait_for_the_human_and_scope_the_reads(h: Harness, repo_dir: Path):
    from sqlalchemy import select

    from app.models import Task
    from app.orchestration.prompts import PermissionRequest, Plan, PlannedTask, ReadRequest, TaskResult

    pid = await h.project_id()
    await h.client.patch(
        f"/api/projects/{pid}",
        json={"repo_path": str(repo_dir), "permissions": {"repo.read": {"level": "delegate", "scope": ["src/**"]}}},
    )
    plan = Plan(
        summary="two tasks",
        tasks=[
            PlannedTask(
                key="T1",
                title="Read the reports",
                assignee="researcher",
                permissions=[
                    PermissionRequest(capability="repo.read", scope=["reports/**"], reason="results live there"),
                    PermissionRequest(capability="network", scope=[], reason="download it"),
                ],
            ),
            PlannedTask(key="T2", title="Read the code", assignee="engineer"),
        ],
    )

    def task_script(prompt: str, n: int):
        if n == 1:
            return TaskResult(
                reads=[
                    ReadRequest(tool="repo.read_file", args={"path": "reports/summary.md"}),
                    ReadRequest(tool="repo.read_file", args={"path": "src/pkg/model.py"}),
                ]
            )
        return TaskResult(summary="done")

    scripted(h, plan, task_script)
    wid = await start_goal(h, pid)
    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "waiting_approval"
    [grant] = [a for a in await pending(h, pid) if a["kind"] == "grant"]
    assert "reports/**" in grant["title"] and grant["risk_level"] == "low"
    with h.ctx.tx() as s:
        t1 = s.scalars(select(Task).where(Task.workflow_id == wid, Task.key == "T1")).one()
        assert t1.status == "waiting_approval"
        assert [g["status"] for g in t1.grants] == ["pending", "refused"]  # network is always off

    await h.post(f"/api/projects/{pid}/approvals/{grant['id']}/decision", {"decision": "approve"}, 200)
    await h.idle()
    with h.ctx.tx() as s:
        tasks = {t.key: t for t in s.scalars(select(Task).where(Task.workflow_id == wid))}
        t1, t2 = tasks["T1"], tasks["T2"]
        assert t1.grants[0]["status"] == "granted" and t1.grants[0]["source"] == "human"
        # T1 was granted reports/** by the human (beyond the src/** ceiling) and has no src/** grant.
        r1 = {c["args"]["path"]: c for c in t1.input["reads"][0]["calls"]}
        assert "PPO loses" in r1["reports/summary.md"]["result"]
        assert "outside the task's read permission" in r1["src/pkg/model.py"]["error"]
        # T2 got the default grant: the delegated src/** only.
        assert t2.grants == [{"capability": "repo.read", "scope": ["src/**"], "status": "granted", "source": "default"}]
        r2 = {c["args"]["path"]: c for c in t2.input["reads"][0]["calls"]}
        assert "error" in r2["reports/summary.md"] and "SIGN CHECK" in r2["src/pkg/model.py"]["result"]


async def test_read_off_hides_the_repository_from_tasks(h: Harness, repo_dir: Path):
    from app.orchestration.prompts import Plan, PlannedTask, ReadRequest, TaskResult

    pid = await h.project_id()
    await h.client.patch(
        f"/api/projects/{pid}",
        json={"repo_path": str(repo_dir), "permissions": {"repo.read": {"level": "off", "scope": ["**"]}}},
    )
    plan = Plan(tasks=[PlannedTask(key="T1", title="Try to read", assignee="researcher")])

    def task_script(prompt: str, n: int):
        assert "no permission to read it" in prompt and "src/pkg/model.py" not in prompt
        return TaskResult(summary="done") if n > 1 else TaskResult(reads=[ReadRequest(tool="repo.list", args={})])

    seen = scripted(h, plan, task_script)
    await start_goal(h, pid)
    assert seen and all(len(p) == 2 for p in seen.values())


async def test_rejecting_the_excess_keeps_the_part_inside_the_ceiling(h: Harness, repo_dir: Path):
    from sqlalchemy import select

    from app.models import Task
    from app.orchestration.prompts import PermissionRequest, Plan, PlannedTask, ReadRequest, TaskResult

    pid = await h.project_id()
    await h.client.patch(
        f"/api/projects/{pid}",
        json={"repo_path": str(repo_dir), "permissions": {"repo.read": {"level": "delegate", "scope": ["src/**"]}}},
    )
    plan = Plan(
        tasks=[
            PlannedTask(
                key="T1",
                title="Read code and reports",
                assignee="researcher",
                permissions=[PermissionRequest(capability="repo.read", scope=["src/pkg/**", "reports/**"])],
            )
        ]
    )

    def task_script(prompt: str, n: int):
        if n == 1:
            return TaskResult(
                reads=[
                    ReadRequest(tool="repo.read_file", args={"path": "src/pkg/model.py"}),
                    ReadRequest(tool="repo.read_file", args={"path": "reports/summary.md"}),
                ]
            )
        return TaskResult(summary="done")

    scripted(h, plan, task_script)
    wid = await start_goal(h, pid)
    [grant] = [a for a in await pending(h, pid) if a["kind"] == "grant"]
    assert grant["title"] == "T1: repo.read → reports/**"  # only the excess
    await h.post(f"/api/projects/{pid}/approvals/{grant['id']}/decision", {"decision": "reject"}, 200)
    await h.idle()
    with h.ctx.tx() as s:
        t1 = s.scalars(select(Task).where(Task.workflow_id == wid, Task.key == "T1")).one()
        assert [(g["scope"], g["status"]) for g in t1.grants] == [
            (["src/pkg/**"], "granted"),
            (["reports/**"], "refused"),
        ]
        calls = {c["args"]["path"]: c for c in t1.input["reads"][0]["calls"]}
        assert "SIGN CHECK" in calls["src/pkg/model.py"]["result"]
        assert "outside the task's read permission" in calls["reports/summary.md"]["error"]
