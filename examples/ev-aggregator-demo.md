# Demo scenario: RL coordination of EV aggregators (synthetic)

Goal (in Mock mode, **Use the demo goal** under the composer fills it in):

> Design a reinforcement learning framework for coordinating electric vehicle aggregators to
> provide grid services.

In Mock mode every reply is simulated and marked **Simulated**. No paper, DOI or result is real.

| Step | Who | What you see |
| --- | --- | --- |
| 1 | Research Manager | A plan with three tasks: T1 evidence scan (@researcher), T2 formulation (@engineer), T3 algorithm and experiment design (@engineer, after T1 and T2). Tasks appear as cards on the canvas. |
| 2 | Research Specialist | T1: solution families, search queries instead of citations, candidate gaps. Writes `literature/evidence_plan.md` automatically (new draft note). |
| 3 | Engineer & Reviewer | T2: constrained-MDP formulation in LaTeX. Proposes writing `documents/problem_formulation.md`, a formal document, so **the workflow pauses** (approval 1). |
| 4 | You | Approve (file written), Reject (file not written, work continues) or Request changes (T2 re-runs with your note). |
| 5 | Engineer & Reviewer | T3: PPO with an action-projection layer, baselines, protocol, risks. |
| 6 | Engineer & Reviewer | Peer review of all three outputs. |
| 7 | Research Manager | A recommendation with reason, alternatives, expected outcome, risk and cost: **approval 2**. |
| 8 | You | Approve → a report is written to `reports/`. Request changes → re-plan as revision 1. Reject → the workflow closes. |

Afterwards, check **Memory** (the decision is stored as confirmed by you, agent findings as
unverified or agent inference), **Files** (`decisions/` holds a record of each decision) and the
**Activity** log.

Try also: stop the backend while an approval is pending, start it again and approve. The workflow
continues where it stopped.
