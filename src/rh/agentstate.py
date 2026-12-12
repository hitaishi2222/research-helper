"""Per-agent runtime state — `.rh/agents/<name>.json`, one file per spawned agent.

Written when an agent is opened and rewritten by `rh agent done`. `rh agent
status` reads this directory; `.rh/logs/spawns.jsonl` stays the append-only
spawn history. The name keys the brief (`.rh/briefs/`), the report
(`.rh/reports/`) and this file, so a second agent of one role can never
overwrite the first one's work.

States: `open` (a session is expected to report) and the outcomes it can report
— `ok`, `blocked`, `failed`, `closed`. `closed` records a rule-13 close with no
report, which is the only outcome that does not demand one.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from . import paths
from .add import slugify

OPEN = "open"
# What an agent reports. `ok` is recorded as state `done` so `rh agent status`
# reads like a sentence; the outcome keeps the agent's own word. `closed` is the
# rule-13 close of a pane that never reported.
OUTCOMES = ("ok", "blocked", "failed", "closed")

# Roles are addressed by a short tag in the pane and the state file:
# rh-<project>-RES-1, rh-<project>-REV-2. The project prefix keeps two projects
# running at once from sharing a pane name. Unknown roles fall back to their
# first three letters (coder → COD).
ROLE_TAGS = {
    "orchestrator": "ORC",
    "literature": "LIT",
    "researcher": "RES",
    "reviewer": "REV",
    "critique": "CRI",
    "writer": "WRI",
    "graphiker": "GRF",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def clean_name(name: str) -> str:
    """A role is a lowercase file stem: no separators that escape the dir."""
    return (
        re.sub(r"[^a-z0-9._-]+", "-", (name or "").strip().lower()).strip("-.")
        or "agent"
    )


def clean_agent_name(name: str) -> str:
    """A name is a file stem; the tag keeps its case (`RES-1`)."""
    return (
        re.sub(r"[^A-Za-z0-9._-]+", "-", (name or "").strip()).strip("-.")
        or "agent"
    )


def role_tag(role: str) -> str:
    """`researcher` → `RES`; an unknown role → its first three letters."""
    key = clean_name(role)
    return ROLE_TAGS.get(key) or re.sub(r"[^a-z0-9]", "", key)[:3].upper() or "AGT"


def agents_dir(root: Path) -> Path:
    return paths.rh_dir(root) / "agents"


def state_file(root: Path, name: str) -> Path:
    return agents_dir(root) / f"{clean_agent_name(name)}.json"


def brief_path(root: Path, name: str) -> Path:
    return paths.rh_dir(root) / "briefs" / f"{clean_agent_name(name)}.md"


def report_path(root: Path, name: str) -> Path:
    return paths.rh_dir(root) / "reports" / f"{clean_agent_name(name)}.md"


def names_in_use(root: Path) -> set[str]:
    """Every name a state file or brief already holds — open or finished.

    Finished names count too: reusing one would overwrite the record and the
    report path of an agent whose work is still evidence. A brief reserves its
    name before the pane exists, so two concurrent spawns of one role cannot
    derive the same name.
    """
    used: set[str] = set()
    d = agents_dir(root)
    if d.is_dir():
        used |= {f.stem for f in d.glob("*.json") if f.is_file()}
    briefs = paths.rh_dir(root) / "briefs"
    if briefs.is_dir():
        used |= {f.stem for f in briefs.glob("*.md") if f.is_file()}
    return used


def name_prefix(env: dict) -> str:
    """`rh-<project>-`, the part that keeps two projects out of each other's panes."""
    project = slugify(str((env.get("project") or {}).get("name") or "")) or "project"
    return f"rh-{project}-"


def _next_number(env: dict, role: str, tag: str, used: set[str]) -> int:
    """One past the highest number this role has ever used in this project.

    Three name shapes count: the current `rh-<project>-RES-14`, the 0.2.6 short
    `RES-14`, and the pre-0.2.6 `rh-<project>-researcher-14` (or unnumbered).
    A project that already ran fourteen researchers continues at 15 instead of
    reusing a number its reports and STATUS.md already mention.
    """
    prefix = name_prefix(env)
    current = re.compile(
        rf"^(?:{re.escape(prefix)})?{re.escape(tag)}(?:-(\d+))?$", re.I
    )
    legacy = re.compile(
        rf"^{re.escape(prefix)}{re.escape(clean_name(role))}(?:-(\d+))?$", re.I
    )
    highest = 0
    for name in used:
        m = current.fullmatch(name)
        if m:
            highest = max(highest, int(m.group(1) or 1))
        m = legacy.fullmatch(name)
        if m:
            highest = max(highest, int(m.group(1) or 1))
    return highest + 1


def derive_name(root: Path, env: dict, role: str, suffix: str = "") -> str:
    """`rh-<project>-RES-1`, numbered per role; `--name pilot` → `…-RES-pilot`.

    The suffix is mechanical on purpose: uniqueness must not depend on someone
    remembering to pass `--name`. A `--name` value is used as the suffix when
    given, and still falls back to a number if that exact name is taken.
    """
    tag = role_tag(role)
    base = f"{name_prefix(env)}{tag}"
    used = names_in_use(root)
    taken = {name.lower() for name in used}
    if suffix and suffix.strip():
        base = f"{base}-{clean_name(suffix)}"
        if base.lower() not in taken:
            return base
        n = 2
        while f"{base}-{n}".lower() in taken:
            n += 1
        return f"{base}-{n}"
    n = _next_number(env, role, tag, used)
    while f"{base}-{n}".lower() in taken:
        n += 1
    return f"{base}-{n}"


def load(root: Path, name: str) -> dict | None:
    f = state_file(root, name)
    if not f.is_file():  # `rh agent done res-1` still finds RES-1.json
        match = [
            p
            for p in agents_dir(root).glob("*.json")
            if p.stem.lower() == clean_agent_name(name).lower()
        ]
        if len(match) != 1:
            return None
        f = match[0]
    try:
        rec = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return rec if isinstance(rec, dict) and rec.get("name") else None


def all_records(root: Path) -> list[dict]:
    d = agents_dir(root)
    if not d.is_dir():
        return []
    rows: list[dict] = []
    for f in sorted(d.glob("*.json")):
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue  # a torn state file must not hide the others
        if isinstance(rec, dict) and rec.get("name"):
            rows.append(rec)
    return sorted(rows, key=lambda r: str(r.get("started") or ""))


def open_records(root: Path) -> list[dict]:
    return [r for r in all_records(root) if r.get("state") == OPEN]


def open_names(root: Path) -> list[str]:
    return [str(r["name"]) for r in open_records(root)]


def save(root: Path, rec: dict) -> Path:
    f = state_file(root, str(rec["name"]))
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(rec, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return f


def write_open(
    root: Path,
    *,
    name: str,
    role: str,
    model: str = "",
    mode: str = "",
    report: str = "",
    brief: str = "",
    source: str = "",
    pid: int | None = None,
) -> dict:
    """Record a freshly opened agent. Called by `rh spawn` after it opens."""
    stamp = now_iso()
    rec = {
        "name": clean_agent_name(name),
        "role": role,
        "state": OPEN,
        "outcome": "",
        "report": report,
        "brief": brief,
        "model": model,
        "mode": mode,
        "source": source,
        "pid": pid,
        "started": stamp,
        "updated": stamp,
    }
    save(root, rec)
    return rec


def _resolve(root: Path, report: str) -> Path:
    p = Path(report)
    return p if p.is_absolute() else (root / p)


@paths.serialized_root
def mark_done(
    root: Path,
    name: str,
    *,
    report: str | None = None,
    outcome: str = "ok",
) -> dict:
    """Record an agent's completion. Raises ValueError when it may not.

    `ok`, `blocked` and `failed` need a report file with something in it: the
    marker exists so the Orchestrator has an answer to read, and an empty file
    is not an answer. `closed` is the rule-13 close and needs no report.
    """
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome must be one of {', '.join(OUTCOMES)}, got {outcome!r}")
    rec = load(root, name)
    if rec is None:
        raise ValueError(
            f"no agent named {clean_agent_name(name)!r} — `rh agent status` lists what is open"
        )
    path = report or rec.get("report") or str(report_path(root, str(rec["name"])))
    target = _resolve(root, str(path))
    if outcome != "closed":
        if not target.is_file():
            raise ValueError(
                f"no report at {target} — write it first, or close the agent with "
                "`--outcome closed` (rule 13)"
            )
        if target.stat().st_size == 0:
            raise ValueError(f"{target} is empty — an empty report is not an answer")
    rec["state"] = "done" if outcome == "ok" else outcome
    rec["outcome"] = outcome
    rec["report"] = str(path)
    rec["updated"] = now_iso()
    save(root, rec)
    return rec
