# ADR 0009: Each project is a readable local folder, with its canvas stored as a file

- Status: Accepted (2026-12-06)
- Date: 2026-12-06
- Amends: [ADR 0008](0008-repository-access-coding-and-experiments.md) section 3 (an attached
  repository is never written)
- Part of: [the v2 redesign](../redesign-v2.md), step 1
- Note: Renamed to Coralfish; see [redesign-v2.md section 11](../redesign-v2.md#11-rename-to-coralfish-owner-decision-2026-12-06).

## Context

ResearchOS is local-first, but the owner cannot see a project on disk:

- Each project's files live in `data/workspaces/prj_<id>/` inside the ResearchOS checkout. The
  folder names are ids, so the owner cannot tell which folder is which in Finder.
- Creating a project is a form at the bottom of Settings. Nothing in the UI shows where its files are.
- Six `prj_*` folders exist on the owner's machine. Some belong to projects that were deleted.

The owner wants every project to be a folder they can open in Finder, VS Code or git, with the
agents' work in it as plain files. Some projects belong next to their code: a study about
`sg_ev_aggregator_rl` should live in that repository.

The v2 design also adds a **canvas**: agent outputs placed as cards, connected, in nested boards.
Its layout must live somewhere the owner can read too.

## Decision

### 1. Two placements, chosen when the project is created

| Placement | Folder | When |
| --- | --- | --- |
| `own` | `<projects root>/<slug>/`; the root defaults to `~/ResearchOS`, set by `RESEARCHOS_PROJECTS_DIR` | default |
| `repo` | `<repo>/research/<slug>/` in a local git repository the owner picks; that repository becomes the project's attached repository (ADR 0008) | the study belongs with the code |

- `Project` gains `slug`, `placement` (`own` | `repo`) and `folder_path` (absolute). `repo_path`
  keeps its meaning: the attached repository.
- An `own` project may still attach a repository later, as today.
- **Slug.** Lowercase ASCII letters, digits and single hyphens, at most 60 characters, derived
  from the name and editable at creation. When a name yields nothing (for example a Chinese name),
  the slug is `project-<6 hex>`. It must be unique inside its parent folder; `-2`, `-3`… is added
  when needed. The slug never changes after creation. Renaming a project changes only its name.
- **Refused targets.** Creation fails if the target folder exists and is not empty. It also fails
  if the folder would be inside `.git/`, inside the ResearchOS checkout, or the owner's home folder
  itself. Paths are checked after resolving symlinks.

### 2. Folder layout

```text
<folder>/
  README.md          goal and description, written at creation, kept in sync by ResearchOS
  canvas.json        canvas layout (section 4)
  .researchos/
    project.json     {"id": "prj_…", "created_at": …}: lets ResearchOS recognise a moved folder
  context/  literature/  notes/  data/  experiments/  figures/  reports/  documents/  decisions/
```

- `notes/` is new; `code/` is dropped. Code lives in the attached repository and in task
  worktrees (ADR 0008), never in the project folder.
- `documents/` stays protected: every agent write there needs the human's approval.
- Experiment job outputs stay under `data/jobs/` for now. Moving them into `experiments/` is a later
  step, so the sandbox profile (ADR 0008 step 4) is not touched here.
- The database (`data/researchos.db`) stays in the ResearchOS data folder. It holds the history:
  chat, tasks, approvals, usage. The project folder holds the files and the layout. A project is
  both. Deleting a project in the app never deletes its folder.

### 3. Confinement stays the same

- `Workspace` is rooted at `folder_path`. `Workspace.resolve` keeps every check: relative paths
  only, no `..`, no NUL, no symlinks along the path, final target inside the root.
- **Exception to ADR 0008 section 3 for `repo` placement.** ResearchOS writes inside the attached
  repository, but only below `research/<slug>/`, and only through `Workspace`.
  - `RepoView` stays read-only for the whole repository. The project folder is not excluded from it,
    so agents can also read their notes through repository tools.
  - Code changes still happen only in task worktrees under the ADR 0008 checks.
  - Nothing else in the repository is ever written. ResearchOS never runs `git add` or commits in
    the owner's working tree.
  - The files show up as untracked changes in the repository. Whether `research/` is committed or
    ignored is the owner's choice per repository; ResearchOS does not edit `.gitignore`.
- A folder that disappears or moves shows as "folder missing" in the app.
  - Work that needs files pauses; nothing is recreated silently.
  - The owner can point the project at the moved folder. ResearchOS accepts it only if
    `.researchos/project.json` holds the same project id.

### 4. Canvas: layout in `canvas.json`, state in the database

AGENTS.md says the database is the source of truth. The canvas keeps that rule:

- `canvas.json` holds **layout only**: boards, cards (position, size, board, kind, author agent) and
  edges. Each card points with `ref` at a database row (task, approval, job, message) or at a
  project-relative file path. The content and the state shown on a card always come from that row
  or file.
- Schema version 1:

  ```json
  {
    "v": 1,
    "boards": { "root": { "title": "Study" }, "b_datasets": { "title": "Datasets", "parent": "root" } },
    "cards": {
      "c_goal": { "board": "root", "kind": "goal", "x": 32, "y": 64, "w": 340, "h": 120, "ref": "workflow:wf_…" },
      "c_notes": { "board": "root", "kind": "note", "x": 32, "y": 236, "w": 250, "h": 170,
                   "ref": "file:notes/survey.md", "author": "agt_…" }
    },
    "edges": [ { "from": "c_goal", "to": "c_notes" } ]
  }
  ```

  The card kinds are `goal`, `note`, `file`, `paper`, `code`, `run`, `approval`, `board`, `sticky`
  and `task`. A ref that no longer resolves renders as "missing" and is never invented.
- **Who writes:**
  - The backend adds cards when work produces something: a file written, code committed, a job
    started, an approval created. It places them in a free slot near the related card.
  - The human moves, resizes, groups and deletes cards through `PUT /api/projects/{pid}/canvas`
    with the version they last read. A stale version is refused, and the client refetches and
    retries.
  - Agents never edit the layout. No tool writes `canvas.json`, and `Workspace` refuses agent writes
    to it and to `.researchos/`.
- **Writing the file.** ResearchOS writes `canvas.json` atomically (temporary file, then rename).
  If the owner edits it by hand and leaves it invalid, ResearchOS keeps serving the last valid
  version, reports the error, and does not overwrite the file until it parses again.
- Changes emit `canvas.updated`. The client refetches, as for every other event.

### 5. Opening the folder

`POST /api/projects/{pid}/reveal` with `{"target": "finder" | "vscode"}`:

- The command is an argv list: `open -R <folder>`, or `open -a "Visual Studio Code" <folder>`.
- The path comes from the database, never from the request.
- If VS Code is not installed, the endpoint returns a clear error.
- On Linux, `finder` uses `xdg-open` and `vscode` uses `code` if it is on `PATH`. Otherwise the
  endpoint returns an error.
- The server stays bound to loopback, as everywhere.

### 6. Existing projects

There is no automatic move. On first start after this change:

1. ResearchOS backs up the database, as `migrate.py` already does. An Alembic migration then adds
   the new columns.
2. Each project still in `data/workspaces/prj_<id>/` is listed as "not yet moved" and keeps working
   from there. Its `folder_path` points at the old folder and its `placement` is `own`.
3. The app offers "Move to `~/ResearchOS/<slug>`". This **copies** the folder, writes
   `.researchos/project.json`, switches `folder_path` and leaves the old folder in place.
4. Folders in `data/workspaces/` with no project in the database are listed for the owner. They are
   never deleted automatically. A separate action removes old folders after the owner confirms them
   one by one.

## Consequences

- The owner can open, back up, search and version every project with ordinary tools. Agent output
  becomes plain Markdown, CSV and figures in a named folder.
- The project's files and its history live in two places (folder and database). Moving the folder
  is supported through the marker file. Copying a project to another machine moves the files but
  not the chat and task history; exporting the history is a later feature.
- `repo` placement puts ResearchOS writes inside a repository. The write area is one folder, the
  same `Workspace` checks apply, and code still goes through worktrees. But untracked files appear
  in the owner's `git status`, which the UI says at creation.
- Hand edits to `canvas.json` are possible but not required. A broken edit never loses layout,
  because the last valid version is kept.
- Tests to add: slug rules and refused targets; both placements; `Workspace` confinement with a
  `repo` placement (no write outside `research/<slug>/`, symlink escape refused); agents refused
  on `canvas.json` and `.researchos/`; stale canvas version refused; invalid hand edit kept safe;
  the reveal endpoint ignores request paths; the copy-based move of an old workspace; orphan folders
  listed, not deleted.

## Open questions

- Should `research/` be committed in the repository by default? The proposal is to leave it to the
  owner and say so at creation.
- Should experiment outputs move from `data/jobs/` into `experiments/`? That needs a change to the
  sandbox profile and its own tests.
