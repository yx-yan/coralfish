# ADR 0011: Open an existing folder and work in it in place

- Status: Accepted (2026-12-06)
- Date: 2026-12-06
- Amends: [ADR 0009](0009-local-project-folders-and-canvas.md) (placements, layout, refused
  targets) and [ADR 0008](0008-repository-access-coding-and-experiments.md) section 3 for this
  placement only

## Context

ADR 0009 gives every project a new, empty folder (`~/Coralfish/<slug>` or `<repo>/research/<slug>`)
with fixed subfolders, and coding tasks write to `coralfish/` branches in worktrees. The owner wants
to point Coralfish at a folder they already work in, like opening it in an editor, and have the
agents work on those files directly.

## Decision

### 1. A third placement, `folder`

- `POST /api/projects` with `placement: "folder"` and `folder_path` opens an existing folder.
  `folder_path` is the folder itself; the project's name defaults to the folder name in the UI.
- Refused: a path that is not an existing real folder (symbolic links included), the home folder
  or a disk root, anything inside `.git/` or `.coralfish/`, and any folder that is, contains or is
  inside the Coralfish checkout or its data folder (agents could otherwise read the database). A
  folder already open as a project is refused.
- Coralfish writes only `.coralfish/`: `project.json` (id, placement), `canvas.json` (the canvas;
  a `canvas.json` at the folder root stays the owner's file) and a `.gitignore` containing `*`, so
  `git status` stays clean. No README and no fixed subfolders.
- Platform records (final reports and decision records) go to `.coralfish/reports/` and
  `.coralfish/decisions/` (`Workspace.write_record`), not into the owner's files. The app still
  shows them; agents cannot write there.
- If the folder is a git repository, it is also the project's attached repository (read tools and
  the planning listing). It cannot be detached or swapped.

### 2. Agent writes: the `repo.write` ceiling decides

`Workspace(in_place=True)` keeps every `resolve` check and also refuses writes under `.git` and
`.coralfish`. `ToolPolicy` decides `workspace.write_note` / `workspace.write_file` by the project's
`repo.write` ceiling, not by the draft/formal rules of ADR 0009:

| Ceiling | Path matches the scope | Result |
| --- | --- | --- |
| `delegate` | yes | runs at once, may overwrite |
| `delegate` | no | approval |
| `ask` | — | approval |
| `off` | — | refused |

Secret-looking paths (`repo.denied`: `.env`, keys, `*secret*`, `.git`...) are refused for reads
and writes. A new in-place project starts with `repo.write` delegated for `**`; the owner narrows it
in Settings.

### 3. Coding tasks: a checked copy, written back

A coding CLI never runs in the owner's folder.

1. For every run, `services/stage.py` copies the folder into `<data>/stages/<project>/<task>`
   (for git folders, the files `git ls-files --cached --others --exclude-standard` lists; otherwise
   everything outside hidden folders and dependency caches), without symbolic links, `.git`,
   `.coralfish` or secret-looking files, and commits the copy once as its base.
2. The CLI runs there under the same flags and sandbox as in a worktree (ADR 0008 step 3/5).
3. `worktree.check_and_commit` checks the copy from outside the sandbox (scope, links, `.git`,
   size) and commits what is allowed. Tests run on the copy.
4. `stage.apply` writes the committed changes into the owner's folder through `Workspace`, only
   where the folder still holds what the base held; a file the owner changed meanwhile is left
   alone and reported as a conflict (the agent's version stays in the diff).

Coralfish never runs git in the owner's folder: nothing is committed, staged or branched there.
"Delete working copy" removes only the stage.

## Consequences

- The owner sees agent output and code changes in their own folder, in their editor, as ordinary
  uncommitted changes.
- Copying costs time on large folders; more than 20,000 files or 500 MB is refused.
- Experiments without a coding dependency still run on the repository's `HEAD` (ADR 0008 step 4),
  so uncommitted changes in the folder are not part of them. A folder without git has no
  experiments.
- Tests: `backend/tests/test_in_place.py`, `frontend/e2e/projects.spec.ts`.

## Verification

Real run on 2026-12-06 with Claude Code 2.1.335 (claude.ai subscription; manager on sonnet, engineer
on haiku): a temporary git folder with a wrong divisor in `src/calc.py` was opened in place. The
workflow completed in 5 calls (41 s, all billed to the subscription). The manager requested
`repo.write` for `src/calc.py`, which the delegated ceiling granted; the fix was written into the
folder with no conflicts or rejected changes; `HEAD` and the branches were unchanged; `git status`
showed only ` M src/calc.py`; `.env` was not copied to the agent. That run wrote `reports/` and
`decisions/` into the folder, which led to moving them under `.coralfish/`.
