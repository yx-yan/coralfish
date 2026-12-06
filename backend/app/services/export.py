"""Export one workflow as a single Markdown document: goal, plan, every task's output, what
Coralfish observed (code, tests, runs), reviews, the decision, the report, every model call and
the code diffs. Built only from stored records; nothing is summarised or rewritten by a model.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import permissions
from app.models import ActivityEvent, Agent, Approval, Job, Message, ModelCall, Project, Task, Workflow, iso, utcnow
from app.services import worktree
from app.services.workspace import WorkspaceError
from app.services.worktree import WorktreeError

if TYPE_CHECKING:
    from app.services.context import AppContext

LOG_CHARS = 2_000
DIFF_CHARS = 100_000
FILE_LIST = 30
VERIFICATION = {
    "verified": "verified by the agent",
    "unverified": "unverified",
    "agent_inferred": "agent's inference",
}


def _fence(text: str, lang: str = "") -> str:
    """A code fence longer than any backtick run inside the text, so nothing can break out of it."""
    longest = max((len(m) for m in re.findall(r"`+", text or "")), default=0)
    ticks = "`" * max(3, longest + 1)
    return f"{ticks}{lang}\n{(text or '').rstrip()}\n{ticks}"


def _quote(text: str) -> str:
    return "\n".join("> " + line if line else ">" for line in (text or "").strip().splitlines())


def _num(n: int | float | None) -> str:
    return "unavailable" if n is None else f"{n:,}"


def filename(wf: Workflow) -> str:
    return f"coralfish-{wf.id}-r{wf.revision}.md"


def build(ctx: AppContext, s: Session, wf: Workflow) -> str:
    project = s.get(Project, wf.project_id)
    agents = {a.id: a for a in s.scalars(select(Agent).where(Agent.project_id == project.id))}

    def who(agent_id: str | None) -> str:
        a = agents.get(agent_id or "")
        return f"{a.name} (@{a.handle})" if a else "unknown agent"

    tasks = list(
        s.scalars(select(Task).where(Task.workflow_id == wf.id, Task.revision == wf.revision).order_by(Task.created_at))
    )
    keys = {t.id: t.key for t in tasks}
    jobs_by_task: dict[str | None, list[Job]] = {}
    if tasks:
        for j in s.scalars(select(Job).where(Job.task_id.in_([t.id for t in tasks])).order_by(Job.created_at)):
            jobs_by_task.setdefault(j.task_id, []).append(j)
    messages = list(s.scalars(select(Message).where(Message.workflow_id == wf.id).order_by(Message.created_at)))
    calls = list(s.scalars(select(ModelCall).where(ModelCall.workflow_id == wf.id).order_by(ModelCall.created_at)))
    simulated = bool(calls) and all(c.simulated for c in calls)
    out: list[str] = []
    add = out.append

    # ---- overview ------------------------------------------------------------------------------
    add(f"# Workflow {wf.id}: {wf.goal.splitlines()[0][:120]}")
    add("")
    add(
        f"Exported from Coralfish on {iso(utcnow())}, from stored records only. Project: "
        f"**{project.name}** ({project.mode} mode). Text inside quotes and code blocks was written by "
        "agents or programs; headings and tables were written by Coralfish. Paths in the Coralfish data "
        "folder are shown as `<data>` and your home folder as `~`, so the file can be shared."
    )
    if simulated:
        add("")
        add(
            "> **Simulated.** Every model call in this workflow was answered by the Mock provider. "
            "Nothing here is a real model's output or a real result."
        )
    add("")
    add("## Overview")
    add("")
    add("| | |")
    add("| --- | --- |")
    add(f"| Status | {wf.status} (phase {wf.phase}), revision {wf.revision} |")
    add(f"| Started | {iso(wf.created_at)} |")
    add(f"| Finished | {iso(wf.completed_at) or 'not finished'} |")
    add(f"| Model calls | {wf.iterations} |")
    tokens = f"{wf.tokens_in:,} in / {wf.tokens_out:,} out" if wf.tokens_known else "unavailable"
    add(f"| Tokens | {tokens} |")
    add(f"| Active time | {wf.active_seconds:.0f} s |")
    if project.repo_path:
        add(f"| Repository | `{project.repo_path}` (read-only; code goes to separate branches) |")
    if wf.error:
        add(f"| Last error | {wf.error} |")
    add("")
    add("### Goal")
    add("")
    add(_quote(wf.goal))
    if wf.feedback:
        add("")
        add("### Human feedback on the previous plan")
        add("")
        add(_quote(wf.feedback))

    # ---- plan ------------------------------------------------------------------------------------
    add("")
    add("## Plan")
    add("")
    add("| Task | Title | Assigned to | Depends on | Status | Permissions |")
    add("| --- | --- | --- | --- | --- | --- |")
    for t in tasks:
        deps = ", ".join(keys.get(d, "?") for d in t.depends_on) or "-"
        perms = permissions.describe(t.grants).replace("|", "/")
        add(f"| {t.key} | {t.title.replace('|', '/')} | {who(t.assignee_id)} | {deps} | {t.status} | {perms} |")

    # ---- tasks -----------------------------------------------------------------------------------
    add("")
    add("## Tasks")
    for t in tasks:
        add("")
        add(f"### {t.key}: {t.title}")
        add("")
        answered = next(
            (
                m.data
                for m in reversed(messages)
                if m.task_id == t.id and m.kind == "task_output" and (m.data or {}).get("provider")
            ),
            None,
        )
        line = f"Assigned to {who(t.assignee_id)}"
        if answered:
            line += f", answered by `{answered['provider']}` ({answered.get('model')}, via {answered.get('via')})"
        add(line + f". Status: **{t.status}**, attempts: {t.attempts}.")
        if t.description:
            add("")
            add(_quote(t.description))
        if t.acceptance_criteria:
            add("")
            add("Acceptance criteria:")
            add("")
            add("\n".join(f"- {c}" for c in t.acceptance_criteria))
        reads = (t.input or {}).get("reads") or []
        if reads:
            n = sum(len(r.get("calls") or []) for r in reads)
            add("")
            add(f"Read the repository in {len(reads)} round(s), {n} request(s).")
        if t.error:
            add("")
            add(f"**Error:** {t.error}")
        add("")
        add("#### Output")
        add("")
        add(_quote(t.output) if t.output else "*(no output)*")
        data = t.output_data or {}
        findings = data.get("findings") or []
        if findings:
            add("")
            add("#### Findings")
            add("")
            for f in findings:
                status = VERIFICATION.get(f.get("verification", ""), f.get("verification", "unverified"))
                add(f"- **{f.get('title', '')}** ({status}): {f.get('content', '')}")
        if data.get("open_questions"):
            add("")
            add("#### Open questions")
            add("")
            add("\n".join(f"- {q}" for q in data["open_questions"]))
        _code(add, t, data.get("code") or {})
        _runs(add, jobs_by_task.get(t.id, ()))

    # ---- review, decision, report ----------------------------------------------------------------
    reviews = [m for m in messages if m.kind == "review" and m.status == "complete"]
    if reviews:
        add("")
        add("## Peer review")
        for m in reviews:
            of = ", ".join((m.data or {}).get("review_of", {}).get("task_keys", [])) or "the tasks"
            add("")
            add(f"### {who(m.agent_id)} on {of}")
            add("")
            add(_quote(m.content))
    decisions = list(
        s.scalars(
            select(Approval)
            .where(Approval.workflow_id == wf.id, Approval.kind == "decision")
            .order_by(Approval.created_at)
        )
    )
    if decisions:
        add("")
        add("## Decision")
        for a in decisions:
            add("")
            add(f"### {a.title}")
            add("")
            add(
                f"Proposed by {who(a.agent_id)}. **Human decision: {a.status}**"
                + (f" on {iso(a.decided_at)}" if a.decided_at else "")
                + (f'. Note: "{a.decision_note}"' if a.decision_note else "")
                + "."
            )
            add("")
            add(_quote(a.proposed_action))
            if a.reason:
                add("")
                add(f"Reason: {a.reason}")
            if a.alternatives:
                add("")
                add("Alternatives: " + "; ".join(a.alternatives))
            add("")
            add(f"Risk ({a.risk_level}): {a.risk}")
    if wf.report_path:
        add("")
        add("## Report")
        add("")
        try:
            text, truncated = ctx.workspace(project.id).read_text(wf.report_path, max_bytes=200_000)
            add(f"From `{wf.report_path}` in the project workspace:")
            add("")
            add(_quote(text + ("\n[truncated]" if truncated else "")))
        except WorkspaceError as e:
            add(f"*The report `{wf.report_path}` could not be read: {e}*")

    # ---- model calls and timeline ----------------------------------------------------------------
    if calls:
        add("")
        add("## Model calls")
        add("")
        add("| # | Time | Agent | Purpose | Task | Provider | Model | Billing | Tokens in / out | Duration | OK |")
        add("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for i, c in enumerate(calls, 1):
            ok = "yes" if c.ok else "no: " + (c.error or "")[:80].replace("|", "/")
            add(
                f"| {i} | {iso(c.created_at)} | {who(c.agent_id)} | {c.purpose} | {keys.get(c.task_id or '', '-')} "
                f"| {c.provider} | {c.model} | {c.billing or '-'} | {_num(c.tokens_in)} / {_num(c.tokens_out)} "
                f"| {c.duration_ms / 1000:.1f} s | {ok} |"
            )
    events = list(s.scalars(select(ActivityEvent).where(ActivityEvent.workflow_id == wf.id).order_by(ActivityEvent.id)))
    if events:
        add("")
        add("## Timeline")
        add("")
        for e in events:
            add(f"- {iso(e.created_at)} **{e.actor}**: {e.summary}")

    # ---- appendix: diffs -------------------------------------------------------------------------
    coded = [t for t in tasks if ((t.output_data or {}).get("code") or {}).get("commit")]
    if coded:
        add("")
        add("## Appendix: code diffs")
        for t in coded:
            code = t.output_data["code"]
            add("")
            add(f"### {t.key} on `{code['branch']}`")
            add("")
            try:
                stat, text = worktree.diff(code["worktree"], code["base"], max_chars=DIFF_CHARS)
                add(_fence(stat + "\n\n" + text, "diff"))
            except WorktreeError as e:
                add(f"*The branch could not be read (it may have been removed): {e}*")
    add("")
    return _shorten("\n".join(out), ctx.settings.data_dir)


def _shorten(text: str, data_dir: Path) -> str:
    """Hide where things live on this machine: the data folder, then the home folder (user name)."""
    for d in sorted({str(data_dir.resolve()), str(data_dir)}, key=len, reverse=True):
        text = text.replace(d, "<data>")
    home = str(Path.home())
    return text.replace(home + "/", "~/").replace(home, "~")


def _code(add: Any, t: Task, code: dict[str, Any]) -> None:
    if not code.get("branch"):
        return
    add("")
    add("#### Code (observed by Coralfish)")
    add("")
    commit = f"commit `{code['commit'][:10]}`" if code.get("commit") else "no commit"
    add(
        f"Branch `{code['branch']}` from `{(code.get('base') or '')[:10]}`, {commit}. Files: "
        + (", ".join(f"`{f}`" for f in code.get("files") or []) or "none")
        + "."
    )
    for r in code.get("rejected") or []:
        add(f"- Discarded `{r['path']}`: {r['reason']}")
    for x in code.get("tests") or []:
        add("")
        exit_code = f", exit code {x['exit_code']}" if x.get("exit_code") is not None else ""
        add(f"Tests `{x['command']}` run by Coralfish on this branch: **{x['status']}**{exit_code}.")
        if x.get("log_tail"):
            add("")
            add(_fence(x["log_tail"][-LOG_CHARS:], "text"))


def _runs(add: Any, jobs: Any) -> None:
    if not jobs:
        return
    add("")
    add("#### Experiment runs (observed by Coralfish)")
    for j in jobs:
        add("")
        detail = [j.status]
        if j.exit_code is not None:
            detail.append(f"exit code {j.exit_code}")
        if j.duration_s is not None:
            detail.append(f"{j.duration_s:.0f} s")
        if j.peak_mem_mb is not None:
            detail.append(f"peak {j.peak_mem_mb:.0f} MB")
        add(
            f"- **{j.id}** `{j.command}` on {j.branch or 'HEAD'}: "
            + ", ".join(detail)
            + (f". {j.error}" if j.error else "")
        )
        add("")
        add(_fence(shlex.join(j.argv), "sh"))
        out_dir = Path(j.out_dir)
        if out_dir.is_dir():
            files = sorted(
                p.relative_to(out_dir).as_posix()
                for p in out_dir.rglob("*")
                if p.is_file()
                and not p.is_symlink()
                and p.name not in ("sandbox.sb", "output.log")
                and not p.relative_to(out_dir).as_posix().startswith("tmp/")
            )
            if files:
                add("")
                add(
                    "Output files: "
                    + ", ".join(f"`{f}`" for f in files[:FILE_LIST])
                    + (f" and {len(files) - FILE_LIST} more" if len(files) > FILE_LIST else "")
                )
        if j.log_tail:
            add("")
            add(_fence(j.log_tail[-LOG_CHARS:], "text"))
