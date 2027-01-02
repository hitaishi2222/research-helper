"""Task board — openspec-inspired but single-file (.rh/tasks.json).

Avoids spec bloat: one JSON file, phases + steps + subtasks, states
idle | working | complete | cancelled. PLAN.md steps are mirrored here so
`rh tasks` and `rh status` have a machine-readable source.

`cancelled` is the research-death state: a later step proved the plan wrong, so
the task is deliberately dropped. It counts as *resolved* (progress bar) but
never as done.
"""

from __future__ import annotations

import builtins
import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import paths

TASK_STATES = ("idle", "working", "complete", "cancelled")
RESOLVED_STATES = ("complete", "cancelled")
PHASES = [
    (0, "CONFIG"),
    (1, "INTAKE"),
    (2, "ENVIRONMENT"),
    (3, "LITERATURE"),
    (4, "PLAN"),
    (5, "STATE"),
    (6, "IMPLEMENT"),
    (7, "CRITIQUE"),
    (8, "DELIVERABLE"),
    (9, "CLOSE"),
]


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def phase_name(phase: int) -> str:
    name = dict(PHASES).get(phase, "?")
    return f"{phase} {name}"


def unresolved_subtasks(task: dict) -> list[dict]:
    return [
        s for s in task.get("subtasks") or [] if s.get("state") not in RESOLVED_STATES
    ]


def task_state(task: dict) -> str:
    """Effective state: a parent is complete only when its subtasks are resolved.

    Old boards may carry a parent marked complete with idle subtasks; progress,
    display and preflight treat that parent as unfinished until they are done.
    """
    state = task.get("state", "idle")
    if state == "complete" and unresolved_subtasks(task):
        return (
            "working"
            if any(s.get("state") == "working" for s in task.get("subtasks") or [])
            else "idle"
        )
    return state


class TaskStore:
    def __init__(self, root: Path):
        self.root = root
        self.file = paths.tasks_json(root)
        # Set by the permissive load when a bad file had to be discarded.
        self.corrupt = False

    def load(self, *, strict: bool = False) -> dict:
        """Read the board. `strict` refuses a bad file instead of guessing empty.

        Writes use the strict path: a hand edit with a typo must never be saved
        back as an empty board. Display keeps the permissive path and flags
        `self.corrupt` so the caller can warn.
        """
        self.corrupt = False
        empty = {"version": 1, "project_name": "", "current_phase": 0, "tasks": []}
        if not self.file.exists():
            return empty
        problem = ""
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:  # JSONDecodeError subclasses ValueError
            problem, data = f"is not valid JSON ({exc})", None
        if not isinstance(data, dict):
            problem = problem or "is not a JSON object"
        else:
            tasks = data.get("tasks", [])
            if not isinstance(tasks, list):
                problem = "has a `tasks` value that is not a list"
            elif any(
                not isinstance(t, dict) or not str(t.get("id") or "") for t in tasks
            ):
                problem = "has a task without an `id`"
            elif len({t["id"] for t in tasks}) != len(tasks):
                problem = "has two tasks with the same `id`"
        if problem:
            if strict:
                raise ValueError(
                    f"{self.file} {problem} — fix it or restore a copy from "
                    ".rh/.bak/; nothing was written"
                )
            self.corrupt = True
            return empty
        assert isinstance(data, dict)
        data.setdefault("tasks", [])
        if "project_slug" in data:  # renamed in 0.2
            data.setdefault("project_name", data.pop("project_slug"))
        data.setdefault("current_phase", 0)
        for t in data["tasks"]:
            if not isinstance(t.get("phase"), int):
                m = re.search(r"\d+", str(t.get("phase", "")))
                t["phase"] = int(m.group()) if m else 0
        return data

    def save(self, data: dict) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")

    # -- CRUD -----------------------------------------------------------------
    @paths.serialized
    def add(
        self,
        title: str,
        *,
        task_id: str | None = None,
        phase: int = 6,
        owner: str = "researcher",
        state: str = "idle",
        deliverable: str = "",
        verify: str = "",
        depends_on: builtins.list[str] | None = None,
        risk: str = "",
        kind: str = "build",
        timebox: str = "",
        subtasks: builtins.list[str] | None = None,
        side: str = "",
    ) -> dict:
        data = self.load(strict=True)
        task_id = task_id or f"T-{uuid.uuid4().hex[:6]}"
        if any(t["id"] == task_id for t in data["tasks"]):
            raise ValueError(f"task {task_id} already exists")
        if state not in TASK_STATES:
            raise ValueError(f"state must be one of {TASK_STATES}")
        task = {
            "id": task_id,
            "title": title,
            "phase": phase,
            "phase_name": phase_name(phase),
            "owner": owner,
            "state": state,
            "deliverable": deliverable,
            "verify": verify,
            "depends_on": depends_on or [],
            "risk": risk,
            "kind": kind,
            "timebox": timebox,
            "side": side,
            "subtasks": [
                {"id": f"{task_id}.{i + 1}", "title": s, "state": "idle"}
                for i, s in enumerate(subtasks or [])
            ],
            "created_at": now_iso(),
            "updated_at": now_iso(),
        }
        data["tasks"].append(task)
        self.save(data)
        return task

    def get(self, task_id: str) -> dict | None:
        for t in self.load()["tasks"]:
            if t["id"] == task_id:
                return t
            for st in t.get("subtasks", []):
                if st["id"] == task_id:
                    return {**st, "parent": t["id"], "subtask": True}
        return None

    @staticmethod
    def _refuse_removal(tasks, task_id, removed_ids, state, force) -> None:
        if force:
            return
        if state == "working":
            raise ValueError(f"{task_id} is working — finish it or pass --force")
        dependents = [
            t["id"]
            for t in tasks
            if t["id"] not in removed_ids
            and removed_ids & set(t.get("depends_on") or [])
        ]
        if dependents:
            raise ValueError(
                f"{task_id} is a dependency of {', '.join(dependents)} — pass --force"
            )

    @paths.serialized
    def remove(self, task_id: str, *, force: bool = False) -> dict:
        """Drop a task (with its subtasks) or one subtask; ids are never renumbered."""
        data = self.load(strict=True)
        tasks = data["tasks"]
        for t in tasks:
            if t["id"] == task_id:
                removed = {t["id"]} | {s["id"] for s in t.get("subtasks", [])}
                self._refuse_removal(tasks, t["id"], removed, t.get("state"), force)
                tasks.remove(t)
                self.save(data)
                return t
            for st in t.get("subtasks", []):
                if st["id"] == task_id:
                    self._refuse_removal(
                        tasks, task_id, {task_id}, st.get("state"), force
                    )
                    t["subtasks"].remove(st)
                    self.save(data)
                    return {**st, "parent": t["id"], "subtask": True}
        raise KeyError(f"no task {task_id}")

    @paths.serialized
    def reorder(
        self,
        task_id: str,
        *,
        before: str | None = None,
        after: str | None = None,
    ) -> dict:
        """Move a task relative to another in the same phase; list order is display order."""
        if bool(before) == bool(after):
            raise ValueError("pass exactly one of --before or --after")
        target_id = before or after
        if target_id == task_id:
            raise ValueError("cannot move a task relative to itself")
        data = self.load(strict=True)
        tasks = data["tasks"]
        moving = next((t for t in tasks if t["id"] == task_id), None)
        target = next((t for t in tasks if t["id"] == target_id), None)
        if moving is None:
            raise KeyError(f"no task {task_id}")
        if target is None:
            raise KeyError(f"no task {target_id}")
        if moving["phase"] != target["phase"]:
            raise ValueError(
                f"{task_id} is in {phase_name(moving['phase'])}, {target_id} in "
                f"{phase_name(target['phase'])} — a reorder stays inside one phase"
            )
        tasks.remove(moving)
        pos = tasks.index(target)
        tasks.insert(pos if before else pos + 1, moving)
        self.save(data)
        return moving

    @paths.serialized
    def set_fields(self, task_id: str, **fields) -> dict:
        """Correct a task's declared facts (`deliverable`, `verify`, `owner`, `title`).

        A wrong path or check is fixed here, never by hand-editing `tasks.json`
        outside rm/reorder (SKILL.md §1). State moves through `set_state`.
        """
        allowed = {
            "phase",
            "deliverable",
            "verify",
            "owner",
            "title",
            "risk",
            "timebox",
            "kind",
        }
        bad = set(fields) - allowed
        if bad:
            raise ValueError(
                f"cannot change {', '.join(sorted(bad))} — allowed: {', '.join(sorted(allowed))}"
            )
        updates = {k: v for k, v in fields.items() if v is not None}
        if not updates:
            raise ValueError(
                "nothing to change — pass --phase/--deliverable/--verify/--owner/--title"
            )
        if "phase" in updates:
            try:
                new_phase = int(updates["phase"])
            except (TypeError, ValueError):
                raise ValueError(
                    f"phase must be an integer 0-9, got {updates['phase']!r}"
                )
            if new_phase not in range(10):
                raise ValueError(f"phase must be an integer 0-9, got {new_phase!r}")
            updates["phase"] = new_phase
        data = self.load(strict=True)
        for t in data["tasks"]:
            if t["id"] == task_id:
                for key, value in updates.items():
                    if key == "phase":
                        t["phase"] = value
                        t["phase_name"] = phase_name(value)
                    else:
                        t[key] = str(value).strip()
                t["updated_at"] = now_iso()
                self.save(data)
                return t
            for st in t.get("subtasks", []):
                if st["id"] == task_id:
                    if set(updates) - {"title"}:
                        raise ValueError(
                            f"{task_id} is a subtask — only its title can change"
                        )
                    st.update({k: str(v).strip() for k, v in updates.items()})
                    self.save(data)
                    return {**st, "parent": t["id"], "subtask": True}
        raise KeyError(f"no task {task_id}")

    @paths.serialized
    def set_state(self, task_id: str, state: str) -> dict:
        if state not in TASK_STATES:
            raise ValueError(f"state must be one of {TASK_STATES}, got {state!r}")
        data = self.load(strict=True)
        for t in data["tasks"]:
            if t["id"] == task_id:
                pending = unresolved_subtasks(t) if state == "complete" else []
                if pending:
                    listing = ", ".join(
                        f"{s['id']} ({s.get('state', 'idle')})" for s in pending
                    )
                    raise ValueError(
                        f"{task_id} has unfinished subtasks: {listing} — finish or cancel "
                        "them before marking the parent complete"
                    )
                t["state"] = state
                t["updated_at"] = now_iso()
                self.save(data)
                return t
            for st in t.get("subtasks", []):
                if st["id"] == task_id:
                    st["state"] = state
                    self.save(data)
                    return st
        raise KeyError(f"no task {task_id}")

    def list(
        self,
        *,
        phase: int | None = None,
        state: str | None = None,
        side: str | None = None,
        include_sides: bool = False,
    ) -> builtins.list[dict]:
        """The board. Side-project tasks stay out unless asked for by name.

        A side project must never move the main progress bar, gate or preflight
        (`side=` selects one; `include_sides=True` is for a full dump).
        """
        data = self.load()
        out = data["tasks"]
        if side:
            out = [t for t in out if str(t.get("side") or "") == side]
        elif not include_sides:
            out = [t for t in out if not t.get("side")]
        if phase is not None:
            out = [t for t in out if t["phase"] == phase]
        if state:
            out = [t for t in out if task_state(t) == state]
        return out

    @paths.serialized
    def set_phase(self, phase: int) -> None:
        data = self.load(strict=True)
        data["current_phase"] = phase
        self.save(data)

    def current_phase(self) -> int:
        return int(self.load().get("current_phase", 0))

    def summary(self, *, include_sides: bool = False, side: str | None = None) -> dict:
        data = self.load()
        if side:
            tasks = [t for t in data["tasks"] if str(t.get("side") or "") == side]
        elif include_sides:
            tasks = data["tasks"]
        else:
            tasks = [t for t in data["tasks"] if not t.get("side")]
        total = len(tasks)
        states = [task_state(t) for t in tasks]
        complete = sum(1 for s in states if s == "complete")
        working = sum(1 for s in states if s == "working")
        cancelled = sum(1 for s in states if s == "cancelled")
        subtasks_total = sum(len(t.get("subtasks", [])) for t in tasks)
        subtasks_complete = sum(
            1 for t in tasks for s in t.get("subtasks", []) if s["state"] == "complete"
        )
        return {
            "total": total,
            "complete": complete,
            "working": working,
            "cancelled": cancelled,
            "idle": total - complete - working - cancelled,
            "subtasks_total": subtasks_total,
            "subtasks_complete": subtasks_complete,
            "current_phase": int(data.get("current_phase", 0)),
            # cancelled tasks are resolved (decided against), so they unblock the bar
            "pct": round(100 * (complete + cancelled) / total) if total else 0,
        }


# Exit gate text per phase (SKILL.md §3) — shown by `rh tasks phase`, never enforced alone.
PHASE_EXIT = {
    0: ".rh/env.json parses and the user confirmed it",
    1: ".rh/PROBLEM.md has all seven sections (purpose first), user approved",
    2: ".rh/ENVIRONMENT.md notes the tools/versions the user named",
    3: ".rh/LITERATURE.md (+ .rh/OUTPUT_LAYOUT.md when the deliverable has a layout: manuscript/report/presentation), or a user-agreed skip",
    4: ".rh/PLAN.md: both planners agreed + the user approved it",
    5: ".rh/STATUS.md describes reality (phase, step, blockers, history)",
    6: "plan steps checked, tests green, results/ reproduces from a clean run and `rh data check` passes (every result links its script and datasheet)",
    7: "zero open blocking questions from Critique — every numbered concern (`C01`…) has a "
    "status, and the AI failure-mode checklist came back clean or the user called it",
    8: "every claim has an evidence line and `rh verify --strict` passes on the current bytes, "
    "Critique signed off",
    9: "all steps checked, close log written, handoff written, push question answered",
}


_ID_TOKEN = re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:[.-][A-Za-z0-9]+)*\b")
_ID_SHAPE = re.compile(r"[A-Za-z]+\d+[a-z]?(?:\.\d+)?")
_ID_PREFIX = re.compile(r"[A-Za-z]+")


def _id_prefix(value: str) -> str:
    match = _ID_PREFIX.match(value)
    return match.group(0) if match else ""


def unknown_task_ids(root: Path, text: str) -> list[str]:
    """Task-looking ids in `text` that are not on the board (handoff check)."""
    data = TaskStore(root).load()
    tasks = data.get("tasks") or []
    known = {str(t.get("id") or "") for t in tasks}
    for t in tasks:
        known.update(str(s.get("id") or "") for s in t.get("subtasks") or [])
    prefixes = {prefix for k in known if (prefix := _id_prefix(k))}
    prefixes.add("S")
    tokens: set[str] = set()
    for tok in _ID_TOKEN.findall(text or ""):
        if not _ID_SHAPE.fullmatch(tok):
            continue
        if _id_prefix(tok) in prefixes and tok not in known:
            tokens.add(tok)
    return sorted(tokens)


def phase_exit(phase: int, user_plans: bool = False) -> str:
    """The phase's exit gate, as text.

    Phase 4 names its author: with no planner configured the user is the planner
    (`agents.planners.models = []` / `none`), so the gate is user-authored + user
    approval rather than two planners plus the user.
    """
    if phase == 4 and user_plans:
        return ".rh/PLAN.md: written by the user (no planner models configured) + user approval"
    return PHASE_EXIT.get(phase, "")
