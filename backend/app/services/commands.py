"""Experiment command templates (ADR 0008, step 4).

The human writes each experiment command once, in Settings, as a command line with typed
placeholders. An agent picks a command by name and gives a value for each placeholder; code checks
every value against its type and builds the argv list. Agents never write a command line, and the
result is never run by a shell.

Placeholders:

    {python}             the project's interpreter; only as the first word
    {out}                the job's own output folder (the only place a job can write)
    {name:int}           an integer, 0 to 1,000,000,000
    {name:float}         a decimal number, for example 0.001 or 3e-4
    {name:word}          1-64 letters, digits, '_', '.', '-' (no '/', no leading '-')
    {name:choice:a|b|c}  one of the listed words
    {name:path:configs/} a file in the worktree under that folder (checked when the job starts)

A placeholder may sit inside a word, for example `--seed={seed:int}`.

A command may start with environment assignments, as in a shell: `SG_RUNS_ROOT={out} {python} ...`.
Their values may use `{out}` but no agent-filled placeholder, and the variables ResearchOS sets for
the sandbox (PATH, HOME, PYTHONPATH and the like) cannot be replaced.
"""

from __future__ import annotations

import os
import re
import shlex
from pathlib import Path, PurePosixPath
from typing import Any

PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]{0,31})(?::([^{}]{1,300}))?\}")
BUILTIN = ("python", "out")
WORD = re.compile(r"^[A-Za-z0-9_.][A-Za-z0-9_.-]{0,63}$")
FLOAT = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d{1,3})?$")
ENV_WORD = re.compile(r"^([A-Za-z_][A-Za-z0-9_]{0,63})=(.*)$", re.S)
RESERVED_ENV = re.compile(
    r"^(PATH|HOME|TMPDIR|LANG|PYTHONPATH|PYTHONHOME|PYTHONNOUSERSITE|PYTHONSTARTUP|PYTHONDONTWRITEBYTECODE"
    r"|PYTHONUNBUFFERED|MPLCONFIGDIR|DYLD_.*|LD_.*)$"
)
MAX_COMMANDS = 10
MAX_ARGS = 40


class CommandError(ValueError):
    pass


def _check_type(name: str, spec: str) -> str:
    kind, _, rest = spec.partition(":")
    if kind in ("int", "float", "word") and not rest:
        return spec
    if kind == "choice":
        options = rest.split("|")
        if rest and all(WORD.match(o) for o in options) and len(options) <= 20:
            return spec
        raise CommandError(f"{{{name}:choice:...}} needs words separated by '|'.")
    if kind == "path":
        folder = PurePosixPath(rest or ".")
        if folder.is_absolute() or ".." in folder.parts or not rest.endswith("/"):
            raise CommandError(f"{{{name}:path:<folder>/}} needs a folder inside the repository, ending in '/'.")
        return spec
    raise CommandError(f"Unknown placeholder type in {{{name}:{spec}}}: use int, float, word, choice or path.")


def parse(line: str) -> list[str]:
    """Validate one command line from Settings and return its argv template."""
    if not isinstance(line, str) or not line.strip() or len(line) > 2000 or "\0" in line:
        raise CommandError("A command line of at most 2000 characters is required.")
    try:
        argv = shlex.split(line)
    except ValueError as e:
        raise CommandError(str(e)) from e
    if len(argv) > MAX_ARGS:
        raise CommandError(f"More than {MAX_ARGS} words.")
    start = env_count(argv)
    if start == len(argv):
        raise CommandError("Environment assignments need a command after them.")
    for word in argv[:start]:
        name, value = ENV_WORD.match(word).groups()  # type: ignore[union-attr]
        if RESERVED_ENV.match(name):
            raise CommandError(f"{name} is set by ResearchOS for the sandbox and cannot be changed.")
        if any(m.group(1) != "out" or m.group(2) for m in PLACEHOLDER.finditer(value)):
            raise CommandError(f"{name}: an environment value may only use {{out}}.")
    seen: set[str] = set()
    for i, word in enumerate(argv):
        for m in PLACEHOLDER.finditer(word):
            name, spec = m.group(1), m.group(2)
            if name == "python":
                if i != start or word != "{python}":
                    raise CommandError("{python} may only be the whole first word of the command.")
            elif name == "out":
                if spec:
                    raise CommandError("{out} takes no type.")
            elif not spec:
                raise CommandError(f"{{{name}}} needs a type, for example {{{name}:int}}.")
            else:
                _check_type(name, spec)
                if name in seen:
                    raise CommandError(f"{{{name}}} appears twice.")
                seen.add(name)
        if "{" in PLACEHOLDER.sub("", word) or "}" in PLACEHOLDER.sub("", word):
            raise CommandError(f"Unmatched brace in '{word}'.")
    head = argv[start]
    if head != "{python}":
        exe = Path(head)
        if not exe.is_absolute() or not exe.is_file() or not os.access(exe, os.X_OK):
            raise CommandError("A command must start with {python} or the absolute path of an executable.")
    return argv


def env_count(argv: list[str]) -> int:
    """How many leading words are environment assignments."""
    n = 0
    while n < len(argv) and ENV_WORD.match(argv[n]) and not argv[n].startswith("{"):
        n += 1
    return n


def split_env(argv: list[str]) -> tuple[dict[str, str], list[str]]:
    """({name: value}, the command) of a resolved argv."""
    n = env_count(argv)
    env = dict(ENV_WORD.match(w).groups() for w in argv[:n])  # type: ignore[union-attr]
    return env, argv[n:]


def params(argv: list[str]) -> dict[str, str]:
    """{placeholder name: type} for the values an agent must give."""
    out = {}
    for word in argv:
        for m in PLACEHOLDER.finditer(word):
            if m.group(1) not in BUILTIN:
                out[m.group(1)] = m.group(2)
    return out


def describe(argv: list[str]) -> str:
    return shlex.join(argv)


def validate_all(raw: dict[str, str]) -> dict[str, list[str]]:
    if not isinstance(raw, dict) or len(raw) > MAX_COMMANDS:
        raise CommandError(f"Give at most {MAX_COMMANDS} experiment commands, each as name: command line.")
    out = {}
    for name, line in raw.items():
        if not isinstance(name, str) or not re.match(r"^[a-z][a-z0-9_-]{0,31}$", name):
            raise CommandError(f"Command name '{name}' must be 1-32 lowercase letters, digits, '-' or '_'.")
        try:
            out[name] = parse(line)
        except CommandError as e:
            raise CommandError(f"'{name}': {e}") from e
    return out


def _value(name: str, spec: str, raw: Any, cwd: Path) -> str:
    kind, _, rest = spec.partition(":")
    if isinstance(raw, bool) or not isinstance(raw, (str, int, float)):
        raise CommandError(f"'{name}' must be a {kind}.")
    text = str(raw).strip()
    if kind == "int":
        if not re.fullmatch(r"\d{1,10}", text) or int(text) > 1_000_000_000:
            raise CommandError(f"'{name}' must be an integer from 0 to 1,000,000,000.")
        return str(int(text))
    if kind == "float":
        if not FLOAT.match(text) or len(text) > 32:
            raise CommandError(f"'{name}' must be a decimal number.")
        return text
    if kind == "word":
        if not WORD.match(text) or set(text) == {"."}:
            raise CommandError(f"'{name}' must be 1-64 letters, digits, '_', '.' or '-', not starting with '-'.")
        return text
    if kind == "choice":
        if text not in rest.split("|"):
            raise CommandError(f"'{name}' must be one of: {rest.replace('|', ', ')}.")
        return text
    # path
    rel = PurePosixPath(text)
    folder = PurePosixPath(rest)
    if (
        not text
        or len(text) > 300
        or rel.is_absolute()
        or ".." in rel.parts
        or text.startswith("-")
        or any(c in text for c in "\0\n")
        or not str(rel).startswith(str(folder) + "/")
    ):
        raise CommandError(f"'{name}' must be a file path under {rest}")
    full = cwd / rel
    for p in [full, *full.parents]:
        if p == cwd:
            break
        if p.is_symlink():
            raise CommandError(f"'{name}': {text} goes through a symbolic link.")
    if not full.is_file():
        raise CommandError(f"'{name}': {text} is not a file on the branch the job runs on.")
    return str(rel)


def resolve(argv: list[str], values: dict[str, Any], python: str | None, out_dir: Path, cwd: Path) -> list[str]:
    """The argv for a job, or CommandError naming the first bad or missing value."""
    if not isinstance(values, dict):
        raise CommandError("args must be an object of placeholder values.")
    wanted = params(argv)
    extra = sorted(set(values) - set(wanted))
    if extra:
        raise CommandError(
            f"Unknown argument(s): {', '.join(extra)}. This command takes: {', '.join(wanted) or 'none'}."
        )
    missing = [n for n in wanted if n not in values]
    if missing:
        raise CommandError(f"Missing argument(s): {', '.join(missing)}.")
    checked = {n: _value(n, wanted[n], values[n], cwd) for n in wanted}
    start = env_count(argv)
    out = []
    for i, word in enumerate(argv):
        if i == start and word == "{python}":
            if not python:
                raise CommandError("No interpreter is configured for this repository.")
            out.append(python)
            continue

        def sub(m: re.Match[str]) -> str:
            name = m.group(1)
            return str(out_dir) if name == "out" else checked[name]

        out.append(PLACEHOLDER.sub(sub, word))
    return out
