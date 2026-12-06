"""Manager self-staffing (ADR 0010): the Manager may propose new agents in its plan; the code checks
every proposal, the human approves (all, a subset or none), and the agents it creates are temporary.

The Manager never gets an operation on existing agents: proposals only ever create new rows, with a
fresh handle, a non-manager role, the default tools and the role's default instructions.
"""

from __future__ import annotations

import copy
import re
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import CLI_CHOICES, DEFAULT_AGENTS, DEFAULT_TOOLS, cli_models, model_allowed
from app.models import Agent, Approval, Project, Task, Workflow, utcnow
from app.orchestration import prompts
from app.orchestration.common import EngineError
from app.tools import REPO_READ_TOOLS

if TYPE_CHECKING:
    from app.services.context import AppContext

HANDLE = re.compile(r"^[a-z0-9_]{2,20}$")
ROLES = ("researcher", "reviewer", "custom")
KEYS = {"name", "handle", "role", "cli", "model", "reason"}
MAX_PER_PLAN = 3
# Paid API mode only (off by default); a staffed agent never runs there (proposals are refused).
_API_DEFAULT = ("deepseek", "deepseek-v4-pro")
_CUSTOM_PROMPT = (
    "You are a specialist on a small AI team. Do the task you are given within its acceptance criteria, "
    "say what you could not verify, and be concise."
)


def active_agents(s: Session, project_id: str) -> list[Agent]:
    return list(
        s.scalars(
            select(Agent)
            .where(Agent.project_id == project_id, Agent.enabled.is_(True), Agent.archived_at.is_(None))
            .order_by(Agent.position)
        )
    )


def check_proposals(
    s: Session, project_id: str, raw: list[Any], offer: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[str]]:
    """The proposals that pass every check in ADR 0010 section 2, normalised, and one note per dropped
    proposal. Pure apart from reading the project's handles."""
    if not raw:
        return [], []
    if not offer.get("open"):
        return [], [f"No agent was added: {offer.get('reason') or 'staffing is closed'}."]
    taken = set(s.scalars(select(Agent.handle).where(Agent.project_id == project_id)))  # archived too
    limit = min(MAX_PER_PLAN, int(offer.get("slots", 0)))
    accepted: list[dict[str, Any]] = []
    notes: list[str] = []
    for i, p in enumerate(raw):
        label = f"#{i + 1}"
        if isinstance(p, dict) and isinstance(p.get("handle"), str):
            label = "@" + p["handle"].lstrip("@")[:20]

        def drop(why: str, label: str = label) -> None:
            notes.append(f"Proposed agent {label} was not added: {why}.")

        if not isinstance(p, dict):
            drop("it is not an object")
            continue
        extra = sorted(set(p) - KEYS)
        if extra:
            drop(f"a proposal cannot set {', '.join(extra)} (tools, permissions and instructions come from its role)")
            continue
        name = p.get("name")
        handle = p.get("handle")
        role = p.get("role", "custom")
        cli = p.get("cli")
        model = p.get("model") or None
        reason = p.get("reason") or ""
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 80:
            drop("it needs a name of at most 80 characters")
            continue
        if not isinstance(handle, str) or not HANDLE.match(handle.lstrip("@")):
            drop("its handle must be 2-20 lowercase letters, digits or _")
            continue
        handle = handle.lstrip("@")
        if handle in taken:
            drop(f"@{handle} is already used in this project")
            continue
        if role == "manager":
            drop("only the human chooses the manager")
            continue
        if role not in ROLES:
            drop("its role must be researcher, reviewer or custom")
            continue
        if cli not in offer["clis"]:
            drop(f"{cli!r} is not a CLI it may use now")
            continue
        if model is not None and (not isinstance(model, str) or not model_allowed(cli, model)):
            drop(f"model {model!r} is not on the list for {cli}")
            continue
        if not isinstance(reason, str):
            reason = ""
        if len(accepted) >= limit:
            drop(f"the team may grow by {limit} more agent(s) at most")
            continue
        taken.add(handle)
        accepted.append(
            {"name": name.strip(), "handle": handle, "role": role, "cli": cli, "model": model, "reason": reason[:500]}
        )
    return accepted, notes


class StaffingMixin:
    ctx: AppContext

    async def _staffing_offer(self, project_id: str, wf_id: str) -> dict[str, Any]:
        """What the Manager may propose now: the CLIs (and their allowed models) and the free slots."""
        with self.ctx.tx() as s:
            project = s.get(Project, project_id)
            limits = self._limits(s, project, wf_id)  # type: ignore[attr-defined]
            mode = project.mode
            slots = max(0, int(limits.get("team_max", 6)) - len(active_agents(s, project_id)))
            auto = limits.get("auto_staffing") is True
        allowed = cli_models()
        if mode in ("live", "local"):
            return {"open": False, "reason": "the project is not in Subscription, Manual Chat or Mock mode",
                    "clis": {}, "slots": slots, "auto": auto, "mode": mode}  # fmt: skip
        if mode == "manual":
            clis = {"manual": []}
        elif mode == "mock":  # simulated: any CLI
            clis = {c: [m["id"] for m in allowed[c]] for c in CLI_CHOICES}
        else:
            clis = {}
            for c in CLI_CHOICES:
                if c != "manual" and (await self.ctx.gateway.usable(c))[0]:
                    clis[c] = [m["id"] for m in allowed[c]]
        reason = "" if slots else "the team is full"
        if not clis:
            reason = "no CLI is enabled in the Agent Gateway"
        return {"open": bool(clis) and slots > 0, "reason": reason, "clis": clis, "slots": slots, "auto": auto,
                "mode": mode}  # fmt: skip

    def _create_staffed(self, s: Session, wf: Workflow, proposals: list[dict[str, Any]], by: str) -> list[Agent]:
        project = s.get(Project, wf.project_id)
        top = s.scalar(select(func.max(Agent.position)).where(Agent.project_id == wf.project_id))
        prompts_by_role = {a["role"]: a["system_prompt"] for a in DEFAULT_AGENTS}
        tools = list(DEFAULT_TOOLS) + (list(REPO_READ_TOOLS) if project.repo_path else [])
        made = []
        for i, p in enumerate(proposals):
            a = Agent(
                project_id=wf.project_id,
                handle=p["handle"],
                name=p["name"],
                role=p["role"],
                title=p["name"],
                description=p["reason"],
                system_prompt=prompts_by_role.get(p["role"], _CUSTOM_PROMPT),
                cli=p["cli"],
                cli_model=p["model"],
                provider=_API_DEFAULT[0],
                model=_API_DEFAULT[1],
                tools=list(dict.fromkeys(tools)),
                max_output_tokens=16000,
                reasoning_effort="low",
                color="",
                position=(-1 if top is None else top) + 1 + i,
                temporary=True,
                workflow_id=wf.id,
            )
            s.add(a)
            s.flush()
            made.append(a)
            self.ctx.activity(
                s, wf.project_id, by, "agent.created", f"Temporary agent @{a.handle} added", workflow_id=wf.id
            )
            self.ctx.emit(s, wf.project_id, "agent.updated", {"id": a.id})
        return made

    def _note(self, s: Session, wf: Workflow, text: str, kind: str = "staffing.note") -> None:
        self._system_message(s, wf.project_id, text, wf.id)  # type: ignore[attr-defined]
        self.ctx.activity(s, wf.project_id, "system", kind, text, workflow_id=wf.id)

    def _create_tasks(
        self, s: Session, wf: Workflow, plan: prompts.Plan, manager: Agent, not_added: set[str] | None = None
    ) -> None:
        """Tasks from the plan. A task for a handle that is not an active agent goes to the fallback
        agent, and a visible note says so (ADR 0010 section 5): never silently."""
        agents = {a.handle: a for a in active_agents(s, wf.project_id)}
        fallback = next((a for a in agents.values() if a.role != "manager"), manager)
        key_to_id: dict[str, str] = {}
        for pt in plan.tasks:
            if pt.key in key_to_id:
                continue
            wanted = pt.assignee.strip().lstrip("@").lower()
            assignee = agents.get(wanted)
            if assignee is None:
                assignee = fallback
                why = "was not added" if wanted in (not_added or set()) else "does not exist"
                self._note(
                    s,
                    wf,
                    f"{pt.key} was for @{wanted or '?'}, which {why}; given to @{fallback.handle}.",
                    "task.reassigned",
                )
            deps = [key_to_id[k] for k in pt.depends_on if k in key_to_id]  # earlier tasks only: no cycles
            t = Task(
                project_id=wf.project_id,
                workflow_id=wf.id,
                key=pt.key,
                revision=wf.revision,
                title=pt.title,
                description=pt.description,
                assignee_id=assignee.id,
                priority=pt.priority,
                depends_on=deps,
                acceptance_criteria=pt.acceptance_criteria,
                input={"goal": wf.goal, "files": wf.input_files},
                status="backlog" if deps else "pending",
            )
            s.add(t)
            s.flush()
            self._apply_grants(s, wf, t, pt, manager)  # type: ignore[attr-defined]
            key_to_id[pt.key] = t.id
            self.ctx.activity(
                s,
                wf.project_id,
                manager.handle,
                "task.created",
                f"{pt.key} '{pt.title}' assigned to @{assignee.handle}",
                workflow_id=wf.id,
                task_id=t.id,
            )
            self.ctx.emit(s, wf.project_id, "task.updated", {"id": t.id})
        wf.phase = "executing"
        self.ctx.emit(s, wf.project_id, "workflow.updated", {"id": wf.id})

    def _ask_staffing(
        self, s: Session, wf: Workflow, plan: prompts.Plan, proposals: list[dict[str, Any]], manager: Agent
    ) -> None:
        n = len(proposals)
        a = Approval(
            project_id=wf.project_id,
            workflow_id=wf.id,
            agent_id=manager.id,
            kind="staffing",
            title=f"Add {n} agent{'s' if n > 1 else ''} to the team",
            proposed_action="\n".join(
                f"- @{p['handle']} {p['name']} ({p['role']}, {p['cli']}{' · ' + p['model'] if p['model'] else ''}): "
                f"{p['reason']}"
                for p in proposals
            ),
            reason=plan.summary,
            risk="New agents use your plan limits on the CLIs listed. They get the default tools only.",
            risk_level="low",
            payload={"plan": plan.model_dump(), "proposals": proposals, "revision": wf.revision},
        )
        s.add(a)
        s.flush()
        wf.phase = "staffing"
        wf.status = "waiting_approval"
        self._system_message(  # type: ignore[attr-defined]
            s,
            wf.project_id,
            f"Approval needed: the Manager proposes {n} new agent{'s' if n > 1 else ''}. Tasks start once you decide.",
            wf.id,
        )
        self.ctx.activity(s, wf.project_id, "system", "approval.requested", a.title, workflow_id=wf.id)
        self.ctx.emit(s, wf.project_id, "approval.created", {"id": a.id})
        self.ctx.emit(s, wf.project_id, "workflow.updated", {"id": wf.id})

    async def _staff(self, wf_id: str) -> bool:
        """Phase "staffing", after the human decided: create the selected agents (checked again, since
        the gateway or the team may have changed), then the tasks."""
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            a = s.scalars(
                select(Approval)
                .where(Approval.workflow_id == wf_id, Approval.kind == "staffing")
                .order_by(Approval.created_at.desc())
                .limit(1)
            ).first()
            if a is None:
                raise EngineError("The staffing request is missing.")
            if a.status == "pending":
                wf.status = "waiting_approval"
                self.ctx.emit(s, wf.project_id, "workflow.updated", {"id": wf_id})
                return False
            selected = set(a.payload.get("selected") or [])
            proposals = list(a.payload.get("proposals") or [])
            plan = prompts.Plan.model_validate(a.payload["plan"])
            project_id = wf.project_id
        offer = await self._staffing_offer(project_id, wf_id)
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            manager = self._manager(s, project_id)  # type: ignore[attr-defined]
            chosen = [p for p in proposals if p["handle"] in selected]
            ok, notes = check_proposals(s, project_id, chosen, offer)
            for n in notes:
                self._note(s, wf, n)
            made = self._create_staffed(s, wf, ok, "human")
            if made:
                self._note(
                    s,
                    wf,
                    "Added " + ", ".join(f"@{x.handle}" for x in made) + " for this workflow. Keep one to make it "
                    "permanent.",
                    "staffing.added",
                )
            not_added = {p["handle"] for p in proposals} - {x.handle for x in made}
            self._create_tasks(s, wf, plan, manager, not_added)
        return True

    def _decide_staffing(
        self, s: Session, a: Approval, wf: Workflow, decision: str, note: str, selection: list[str] | None
    ) -> None:
        payload = copy.deepcopy(a.payload or {})
        handles = [p["handle"] for p in payload.get("proposals") or []]
        if decision == "approve":
            if selection is None:
                selection = handles
            unknown = [h for h in selection if h not in handles]
            if unknown:
                raise EngineError(f"Not proposed: {', '.join('@' + h for h in unknown)}.")
            payload["selected"] = [h for h in handles if h in selection]
        elif decision == "reject":
            payload["selected"] = []
        else:
            payload["selected"] = []
            wf.revision += 1
            wf.feedback = note
            wf.phase = "planning"
        a.payload = payload

    def _retire_temporary(self, s: Session, wf: Workflow) -> None:
        """When a workflow ends, its temporary agents that were not kept are archived."""
        gone = []
        for a in s.scalars(
            select(Agent).where(
                Agent.project_id == wf.project_id,
                Agent.workflow_id == wf.id,
                Agent.temporary.is_(True),
                Agent.archived_at.is_(None),
            )
        ):
            a.archived_at, a.enabled, a.status = utcnow(), False, "idle"
            gone.append(a.handle)
            self.ctx.emit(s, wf.project_id, "agent.updated", {"id": a.id})
        if gone:
            self._note(
                s,
                wf,
                "Temporary agents archived: " + ", ".join("@" + h for h in gone) + ". Restore one to keep it.",
                "agent.archived",
            )
