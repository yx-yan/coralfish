"""Deterministic mock provider.

It exists so anyone can run the full orchestration (planning, delegation, tool approval, human
decision, resume, report) without an API key. Every message it writes is labelled as simulated,
it never invents citations, DOIs or results, and it reports token usage as unavailable.

Special model ids for testing failure handling:
  mock-fail   -> every call raises a retryable ProviderError
  mock-flaky  -> the first call per instance fails, later calls succeed
  mock-truncate -> a non-retryable "cut off at the output limit" error that still reports usage
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator
from typing import Any

from app.providers.base import ModelRequest, ProviderError, StreamEvent, Usage

BANNER = "> *Simulated output (Mock Provider). No model was called; content is synthetic.*\n\n"


class MockProvider:
    name = "mock"
    simulated = True

    def __init__(self, delay_ms: int = 12):
        self.delay_s = max(delay_ms, 0) / 1000
        self._flaky_failed = False

    def is_configured(self) -> bool:
        return True

    async def stream(self, request: ModelRequest) -> AsyncIterator[StreamEvent]:
        if request.model == "mock-fail":
            raise ProviderError("Simulated provider failure (model 'mock-fail').", retryable=True)
        if request.model == "mock-truncate":
            raise ProviderError(
                "The reply was cut off at the output limit (simulated).", retryable=False, usage=Usage(1000, 4000)
            )
        if request.model == "mock-flaky" and not self._flaky_failed:
            self._flaky_failed = True
            raise ProviderError("Simulated transient failure (model 'mock-flaky').", retryable=True)

        text = render(request.metadata)
        for chunk in _chunks(text):
            if self.delay_s:
                await asyncio.sleep(self.delay_s)
            yield StreamEvent(type="delta", text=chunk)
        yield StreamEvent(type="done", usage=Usage(None, None))


def _chunks(text: str, size: int = 24) -> list[str]:
    parts = re.findall(r"\S+\s*|\s+", text)
    out, buf = [], ""
    for p in parts:
        buf += p
        if len(buf) >= size:
            out.append(buf)
            buf = ""
    if buf:
        out.append(buf)
    return out


def _json_block(obj: Any) -> str:
    return "\n\n```json\n" + json.dumps(obj, indent=2) + "\n```\n"


def _is_ev(goal: str) -> bool:
    g = goal.lower()
    return any(k in g for k in ("electric vehicle", " ev ", "ev aggregator", "grid service", "aggregator"))


# --------------------------------------------------------------------------------------------------
def render(meta: dict[str, Any]) -> str:
    purpose = meta.get("purpose", "chat")
    fn = {
        "plan": _plan,
        "execute_task": _execute,
        "review": _review,
        "synthesize": _synthesize,
        "judge": _judge,
        "report": _report,
        "chat": _chat,
    }.get(purpose, _chat)
    return fn(meta)


def _handle(meta: dict[str, Any], role: str, fallback: str) -> str:
    for a in meta.get("roster", []):
        if a.get("role") == role:
            return a["handle"]
    return fallback


def _plan(meta: dict[str, Any]) -> str:
    goal = meta.get("goal", "")
    rev = int(meta.get("revision", 0))
    feedback = (meta.get("feedback") or "").strip()
    researcher = _handle(meta, "researcher", "researcher")
    engineer = _handle(meta, "reviewer", "engineer")
    note = f' Revision {rev} addresses the human feedback: "{feedback}".' if rev and feedback else ""
    ev = _is_ev(goal)
    t1 = "Literature and evidence scan" + (" for RL-based EV aggregator coordination" if ev else "")
    t2 = "Problem formulation and mathematical model"
    t3 = "Algorithm selection and experiment design"
    tasks = [
        {
            "key": "T1",
            "title": t1,
            "description": "Map the research landscape for the goal, list the evidence the team needs, and "
            "identify candidate research gaps. Do not cite sources that have not been verified." + note,
            "assignee": researcher,
            "priority": "high",
            "depends_on": [],
            "acceptance_criteria": [
                "Lists the main solution families with their trade-offs",
                "States evidence needs as search queries, not invented citations",
                "Names at least two candidate research gaps",
            ],
        },
        {
            "key": "T2",
            "title": t2,
            "description": "Formalise the decision problem: state, action, constraints, objective and "
            "what makes it hard." + note,
            "assignee": engineer,
            "priority": "high",
            "depends_on": [],
            "acceptance_criteria": [
                "Defines state, action and reward/objective precisely",
                "Lists hard constraints and how they are enforced",
                "Flags modelling assumptions that need human confirmation",
            ],
        },
        {
            "key": "T3",
            "title": t3,
            "description": "Using the evidence scan and the formulation, recommend an algorithm, baselines "
            "and an evaluation protocol." + note,
            "assignee": engineer,
            "priority": "medium",
            "depends_on": ["T1", "T2"],
            "acceptance_criteria": [
                "Recommends one primary approach and at least two baselines",
                "Defines metrics and a train/test split",
                "Lists the main risks of the recommendation",
            ],
        },
    ]
    visible = (
        BANNER
        + f"**Plan{f' (revision {rev})' if rev else ''}.** I split the goal into three tasks. "
        + f"@{researcher} scans the evidence, @{engineer} formalises the problem, and once both are done "
        + f"@{engineer} selects the algorithm and experiment design. I will route the results to peer review "
        + "and bring a recommendation to you for approval before anything is finalised."
    )
    if note:
        visible += f"\n\nChanges in this revision:{note}"
    plan: dict[str, Any] = {"summary": "Three-task plan: evidence, formulation, algorithm.", "tasks": tasks}
    proposed = _proposals(meta)
    if proposed:
        tasks[0]["assignee"] = proposed[0]["handle"]
        plan["new_agents"] = proposed
        visible += (
            "\n\nYou asked for new agents, so I propose two: "
            + " and ".join(f"@{p['handle']} ({p['reason'].lower()})" for p in proposed)
            + ". If you add the first one, the evidence scan goes to it."
        )
    return visible + _json_block(plan)


def _proposals(meta: dict[str, Any]) -> list[dict[str, Any]]:
    """Demo of Manager self-staffing (ADR 0010): a goal that asks for new agents gets two proposals,
    on the first CLI the platform offers, when the platform offers staffing at all."""
    offer = meta.get("staffing") or {}
    if not offer.get("open") or "new agent" not in str(meta.get("goal", "")).lower():
        return []
    clis = offer.get("clis") or {}
    cli = "claude_code" if "claude_code" in clis else next(iter(clis), None)
    if cli is None:
        return []
    models = clis.get(cli) or []
    return [
        {
            "name": "Data Scout",
            "handle": "scout",
            "role": "researcher",
            "cli": cli,
            "model": models[-1] if models else "",
            "reason": "Finds public datasets and checks their licences",
        },
        {
            "name": "Critic",
            "handle": "critic",
            "role": "reviewer",
            "cli": cli,
            "model": models[0] if models else "",
            "reason": "Gives a second opinion on the formulation",
        },
    ][: max(1, min(2, int(offer.get("slots", 0))))]


def _execute(meta: dict[str, Any]) -> str:
    title = meta.get("task_title", "")
    role = meta.get("role", "")
    goal = meta.get("goal", "")
    rev = int(meta.get("revision", 0))
    ev = _is_ev(goal)
    t = title.lower()
    sfx = f"_r{rev}" if rev else ""

    if "literature" in t or "evidence" in t or role == "researcher":
        body = _literature(ev)
        data = {
            "summary": "Evidence map with search queries and candidate gaps (no citations invented).",
            "findings": [
                {
                    "title": "Solution families",
                    "content": "Rule-based scheduling, optimisation (LP/MILP/MPC) and model-free RL are the "
                    "three families to compare; RL is attractive under uncertainty but needs constraint handling.",
                    "verification": "unverified",
                },
                {
                    "title": "Candidate gap",
                    "content": "Few studies evaluate aggregator RL against a strong MPC baseline on the same data.",
                    "verification": "unverified",
                },
            ],
            "open_questions": ["Which grid services are the aggregator actually eligible to provide?"],
            "tool_calls": [
                {
                    "tool": "workspace.write_note",
                    "args": {"path": f"literature/evidence_plan{sfx}.md", "content": body},
                    "reason": "Archive the evidence plan as a draft note.",
                }
            ],
        }
        return BANNER + body + _json_block(data)

    if "formulation" in t or "model" in t:
        body = _formulation(ev)
        data: dict[str, Any] = {
            "summary": "Constrained MDP formulation with explicit assumptions.",
            "findings": [
                {
                    "title": "Formulation",
                    "content": "Treat coordination as a constrained MDP; enforce hard limits with an action "
                    "projection layer rather than reward penalties alone.",
                    "verification": "agent_inferred",
                }
            ],
            "open_questions": ["Is a single copper-plate network acceptable, or are zonal limits required?"],
            "tool_calls": [],
        }
        if rev == 0:
            data["tool_calls"].append(
                {
                    "tool": "workspace.write_file",
                    "args": {"path": "documents/problem_formulation.md", "content": body},
                    "reason": "Save the formulation into the formal documents folder for the write-up.",
                }
            )
        return BANNER + body + _json_block(data)

    body = _algorithm(ev)
    data = {
        "summary": "Recommend constrained PPO with MPC and rule-based baselines.",
        "findings": [
            {
                "title": "Recommendation",
                "content": "Primary: PPO with an action-projection safety layer. Baselines: uncontrolled "
                "charging and MPC with perfect foresight as an upper bound.",
                "verification": "agent_inferred",
            }
        ],
        "open_questions": [],
        "tool_calls": [
            {
                "tool": "workspace.write_note",
                "args": {"path": f"experiments/experiment_design{sfx}.md", "content": body},
                "reason": "Archive the experiment design draft.",
            }
        ],
    }
    return BANNER + body + _json_block(data)


def _literature(ev: bool) -> str:
    topic = "EV aggregator coordination for grid services" if ev else "this goal"
    return f"""## Evidence scan: {topic}

**Solution families to compare**

| Family | Strength | Weakness |
| --- | --- | --- |
| Rule-based (e.g. charge-on-arrival, price thresholds) | Transparent, cheap | Ignores forecasts and coupling |
| Optimisation (LP / MILP / MPC) | Strong when forecasts are good | Needs a model, scales poorly with uncertainty |
| Reinforcement learning | Learns policies under uncertainty | Sample-hungry, constraint violations |

**Evidence we still need** (search queries, not citations):
1. `"electric vehicle aggregator" reinforcement learning frequency regulation`
2. `constrained reinforcement learning safe charging scheduling`
3. `model predictive control EV fleet benchmark dataset`

**Candidate research gaps**
- Head-to-head comparison of RL and MPC on the *same* data and market rules.
- Robustness of learned policies when price regimes shift between training and test.

*No paper, DOI or result is cited here because none has been verified in this simulated run.*"""


def _formulation(ev: bool) -> str:
    if not ev:
        return """## Problem formulation

We model the decision problem as a constrained Markov decision process
$\\mathcal{M} = (\\mathcal{S}, \\mathcal{A}, P, r, c, \\gamma)$ and look for

$$\\max_\\pi \\; \\mathbb{E}_\\pi\\Big[\\sum_t \\gamma^t r(s_t, a_t)\\Big] \\quad \\text{s.t.} \\quad \\mathbb{E}_\\pi\\Big[\\sum_t \\gamma^t c(s_t,a_t)\\Big] \\le d.$$

**Assumptions to confirm:** stationarity of the environment, observability of the state."""
    return r"""## Problem formulation

At each interval $t$ the aggregator observes
$s_t = (\text{SoC}_{i,t}, \tau_{i,t}, p_t, \hat p_{t:t+H})$ for connected vehicles $i$
(state of charge, time to departure, price and price forecast) and chooses charging powers $a_t = (P_{i,t})$.

**Objective** (cost plus service revenue):

$$\max_\pi \; \mathbb{E}\Big[\sum_t -p_t \sum_i P_{i,t}\,\Delta t + R^{\text{svc}}_t - \lambda\, \text{Deg}(P_t)\Big]$$

**Hard constraints**

$$0 \le P_{i,t} \le \bar P_i, \qquad \text{SoC}_{i,\text{dep}} \ge \text{SoC}^{\text{req}}_i, \qquad \sum_i P_{i,t} \le \bar P^{\text{site}}.$$

Constraints are enforced by projecting the policy's action onto the feasible set each step.

**Assumptions to confirm:** copper-plate network (no feeder limits), perfect metering of SoC."""


def _algorithm(ev: bool) -> str:
    return r"""## Algorithm selection and experiment design

**Recommendation:** PPO with an action-projection safety layer.

| Candidate | Why / why not |
| --- | --- |
| PPO + projection | Stable on-policy learning; projection guarantees feasibility |
| SAC | Sample-efficient, but harder to keep constraints tight |
| MPC (perfect foresight) | Upper-bound baseline, not deployable |
| Uncontrolled charging | Lower-bound baseline |

**Protocol**
- Train / validation / test split by calendar period, never shuffled.
- Metrics: total cost, unmet energy at departure (kWh), constraint violations, service revenue.
- 5 random seeds; report mean ± std.

**Risks:** price-regime shift between train and test; reward hacking via the service term."""


def _review(meta: dict[str, Any]) -> str:
    n = len(meta.get("task_titles", []))
    visible = (
        BANNER
        + f"## Peer review of {n} task output(s)\n\n"
        + "- The evidence scan correctly avoids unverified citations; the search queries must be run before "
        "any claim is used in writing.\n"
        "- The formulation is consistent with the algorithm choice; the projection layer needs a proof "
        "or test that it preserves feasibility.\n"
        "- The experiment design lacks an ablation of the safety layer. **Recommended addition.**\n\n"
        "Verdict: acceptable to bring to the human for a decision, with the issues above attached."
    )
    data = {
        "verdict": "accept",
        "issues": [
            "Run the evidence-scan queries before citing anything",
            "Add an ablation without the projection layer",
        ],
    }
    return visible + _json_block(data)


def _synthesize(meta: dict[str, Any]) -> str:
    goal = meta.get("goal", "")
    ev = _is_ev(goal)
    action = (
        "Adopt a constrained-MDP formulation solved with PPO plus an action-projection safety layer, "
        "benchmarked against uncontrolled charging and perfect-foresight MPC."
        if ev
        else "Adopt the formulation and algorithm recommended by the team as the working research direction."
    )
    data = {
        "title": "Adopt research direction: constrained PPO with MPC baseline" if ev else "Adopt research direction",
        "proposed_action": action,
        "reason": "Both specialist tasks converge on it, the reviewer accepted it with two fixes, and it "
        "keeps a strong optimisation baseline so a negative RL result is still publishable.",
        "alternatives": [
            "SAC instead of PPO (more sample-efficient, weaker constraint handling)",
            "Pure MPC study without RL (lower risk, smaller contribution)",
        ],
        "expected_outcome": "A reproducible comparison of RL and optimisation baselines with explicit "
        "feasibility guarantees.",
        "risk": "RL may not beat MPC; price-regime shift could make test results look worse than training.",
        "risk_level": "medium",
        "estimated_cost": "No external spend; compute is local CPU",
    }
    visible = (
        BANNER
        + "## Recommendation\n\n"
        + f"**{data['title']}**\n\n{action}\n\n"
        + "This is a research-direction decision, so I have sent it to you for approval. "
        + "Nothing downstream will be finalised until you decide."
    )
    return visible + _json_block(data)


def _judge(meta: dict[str, Any]) -> str:
    visible = (
        BANNER + "## Completion check\n\nEvery task delivered what its acceptance criteria ask, and the review found "
        "no open defect. The completion criteria are met."
    )
    return visible + _json_block({"done": True, "gaps": [], "progress": True})


def _report(meta: dict[str, Any]) -> str:
    goal = meta.get("goal", "")
    outputs = meta.get("task_outputs", [])
    decision = meta.get("decision", "")
    lines = [
        "# Research report (simulated)",
        "",
        BANNER.strip(),
        "",
        f"**Goal.** {goal}",
        "",
        f"**Approved decision.** {decision}",
        "",
        "## Task results",
    ]
    for o in outputs:
        lines += [f"- **{o.get('title', '')}** ({o.get('agent', '')}): {o.get('summary', '')}"]
    lines += [
        "",
        "## Next steps",
        "1. Run the evidence-scan search queries and verify every source before citing it.",
        "2. Implement the projection layer and its unit test.",
        "3. Add the ablation requested in peer review.",
        "",
        "*All results above are synthetic and must not be cited.*",
    ]
    return "\n".join(lines)


def _chat(meta: dict[str, Any]) -> str:
    role = meta.get("role", "")
    text = (meta.get("user_message") or "").lower()
    if role == "manager" and not meta.get("is_handoff"):
        target = None
        if any(k in text for k in ("paper", "literature", "source", "evidence", "survey", "cite")):
            target = _handle(meta, "researcher", "researcher")
        elif any(k in text for k in ("code", "math", "model", "review", "equation", "experiment", "bug")):
            target = _handle(meta, "reviewer", "engineer")
        if target:
            ask = f"Please take this one: {meta.get('user_message', '').strip()}"
            return (
                BANNER
                + f"This is best handled by @{target}; I am handing it over."
                + _json_block({"handoff": target, "handoff_message": ask})
            )
        return (
            BANNER + "Noted. If you want the team to work on this end to end, switch the composer to **Goal** mode "
            "and I will break it into tasks, delegate them, and ask for your approval before anything is "
            "finalised." + _json_block({"handoff": None})
        )
    if role == "researcher":
        return BANNER + (
            "I would start by turning the question into two or three precise search queries and checking "
            "which sources actually exist before relying on any of them. I will not cite anything I have "
            "not verified."
        )
    return BANNER + (
        "From an engineering angle: state the assumptions explicitly, write the smallest test that would "
        "falsify the approach, and only then optimise. Happy to review a concrete draft."
    )
