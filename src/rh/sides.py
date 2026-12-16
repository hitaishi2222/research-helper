"""Side projects — `.rh/sides.json`.

A side project is work a project needs but the main question does not: slides
for a group meeting, a demo, a figure set for a talk. It is tracked, never
mixed in: its tasks carry `side: <key>`, so the main board, the progress bar,
the phase rail and `rh preflight` ignore them, while `rh side` shows their
progress. No extra agent is allocated — whoever is already in the project takes
the work, and a spawn can point at the side by name.

States: `active` (being worked), `paused`, `done`, `dropped`.
"""

from __future__ import annotations

import builtins
import json
from pathlib import Path

from . import paths
from .add import slugify
from .tasks import now_iso

SIDE_STATES = ("active", "paused", "done", "dropped")
REGISTRY = "sides.json"


def sides_path(root: Path) -> Path:
    return paths.rh_dir(root) / REGISTRY


class SideStore:
    def __init__(self, root: Path):
        self.root = root
        self.file = sides_path(root)
        self.corrupt = False

    def load(self, *, strict: bool = False) -> dict:
        self.corrupt = False
        empty = {"version": 1, "sides": []}
        if not self.file.exists():
            return empty
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            if strict:
                raise ValueError(
                    f"{self.file} is not valid JSON ({exc}) — fix it or restore a "
                    "copy from .rh/.bak/; nothing was written"
                )
            self.corrupt = True
            return empty
        if not isinstance(data, dict) or not isinstance(data.get("sides", []), list):
            if strict:
                raise ValueError(
                    f"{self.file} has no `sides` list — nothing was written"
                )
            self.corrupt = True
            return empty
        data.setdefault("sides", [])
        return data

    def save(self, data: dict) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")

    @paths.serialized
    def add(self, name: str, *, purpose: str = "", note: str = "") -> dict:
        data = self.load(strict=True)
        key = slugify(name)
        if not key:
            raise ValueError("a side project needs a name")
        if any(s.get("key") == key for s in data["sides"]):
            raise ValueError(f"side project {key} already exists — `rh side ls`")
        side = {
            "key": key,
            "name": str(name).strip(),
            "purpose": purpose,
            "note": note,
            "state": "active",
            "created_at": now_iso(),
            "updated_at": now_iso(),
        }
        data["sides"].append(side)
        self.save(data)
        return side

    def find(self, name: str) -> dict | None:
        key = slugify(name)
        for s in self.load()["sides"]:
            if (
                s.get("key") == key
                or str(s.get("name") or "").lower() == str(name).strip().lower()
            ):
                return s
        return None

    @paths.serialized
    def set_state(self, name: str, state: str) -> dict:
        if state not in SIDE_STATES:
            raise ValueError(f"state must be one of {SIDE_STATES}")
        side = self.find(name)
        if side is None:
            raise KeyError(f"no side project {name} — `rh side ls`")
        data = self.load(strict=True)
        for s in data["sides"]:
            if s.get("key") == side["key"]:
                s["state"] = state
                s["updated_at"] = now_iso()
                side = s
        self.save(data)
        return side

    def list(self) -> builtins.list[dict]:
        return self.load()["sides"]
