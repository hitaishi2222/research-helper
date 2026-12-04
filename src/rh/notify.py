"""Orchestrator notification — the CLI tells the Orchestrator a pane reported.

Two signals, one truth. `rh agent done` always writes
`.rh/agents/<name>.json` (pull: `rh agent status` / `rh agent wait`). When the
Orchestrator's pane is known, it also sends one short line into that pane
(push), so a finished agent does not look like a spinner until the user notices.

The address is written by `rh resume` from the pane it runs in
(`.rh/orchestrator.json`): `HERDR_PANE_ID`, `TUIOS_PANE_ID` or `TMUX_PANE`,
plus the session when that backend needs one. The send command is data, like
`agents.spawn`: `agents.notify` in env.json, else `backends.<backend>.notify`
in harnesses.json. A backend with no send primitive (a plain terminal, or a
detached agent with no recorded pane) leaves the state file as the only signal;
it is never guessed at, and nothing is typed into a pane we did not address.

Backend sends, from the docs:
  tmux   `tmux send-keys -t <pane> '<line>' Enter` — typed into the pane, so a
         shell (not an agent) at that address is refused by checking
         `pane_current_command` first.
  tuios  `tuios send-agent-message -s <session> -w <pane> '<line>'` — mail in
         the pane's inbox, delivered when the agent is at rest; nothing is typed.
  herdr  `herdr agent prompt <pane> '<line>'` — submits a prompt to the agent,
         including while it is working; it refuses an agent on `blocked`.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from . import config, paths
from .spawn import substitute

SHELLS = {"sh", "bash", "zsh", "fish", "dash", "ksh", "nu", "xonsh", "tmux"}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def address_file(root: Path) -> Path:
    return paths.rh_dir(root) / "orchestrator.json"


def detect() -> dict | None:
    """The backend pane this process runs in, from its own environment."""
    pane = os.environ.get("HERDR_PANE_ID")
    if pane:
        return {
            "backend": "herdr",
            "pane": pane,
            "session": os.environ.get("HERDR_SESSION", ""),
        }
    pane = os.environ.get("TUIOS_PANE_ID")
    if pane:
        return {
            "backend": "tuios",
            "pane": pane,
            "session": os.environ.get("TUIOS_SESSION", ""),
        }
    pane = os.environ.get("TMUX_PANE")
    if pane:
        return {"backend": "tmux", "pane": pane, "session": _tmux_session()}
    return None


def _tmux_session() -> str:
    if not shutil.which("tmux"):
        return ""
    try:
        proc = subprocess.run(
            ["tmux", "display-message", "-p", "#S"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def record(root: Path) -> dict | None:
    """Write `.rh/orchestrator.json` from the pane `rh resume` runs in."""
    addr = detect()
    if not addr:
        return None
    addr["recorded"] = _now()
    f = address_file(root)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(addr, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return addr


def load(root: Path) -> dict | None:
    try:
        addr = json.loads(address_file(root).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(addr, dict) or not addr.get("pane"):
        return None
    return addr


def clear(root: Path) -> None:
    address_file(root).unlink(missing_ok=True)


def resolve_template(env: dict, backend: str) -> tuple[str, str]:
    """(notify template, source) — `agents.notify`, else the backend's shipped one."""
    own = str((env.get("agents") or {}).get("notify") or "").strip()
    if own:
        return own, "agents.notify"
    spec = config.load_backends().get(backend) or {}
    shipped = str(spec.get("notify") or "").strip()
    return shipped, f"backends.{backend}.notify" if shipped else ""


def message(rec: dict) -> str:
    name = str(rec.get("name") or "agent")
    outcome = str(rec.get("outcome") or rec.get("state") or "done")
    report = str(rec.get("report") or "")
    if outcome == "closed":
        return f"{name} closed with no report (rule 13)."
    return (
        f"{name} reported {outcome}" + (f": {report}." if report else ".")
    )


def send(root: Path, env: dict, rec: dict) -> dict:
    """Send the completion line to the recorded Orchestrator pane, best effort.

    Returns {sent, via, detail}. Never raises: a missing address or a failed
    send is reported to the caller, and the state file remains the signal.
    """
    addr = load(root)
    if not addr:
        return {
            "sent": False,
            "via": "",
            "detail": "no Orchestrator pane recorded (rh resume records it; "
            "run it inside the backend pane)",
        }
    backend = str(addr.get("backend") or "")
    here = detect() or {}
    # A detached agent inherited the Orchestrator's pane env; RH_AGENT marks it
    # as the agent, so the inherited pane id is not mistaken for the caller.
    if not os.environ.get("RH_AGENT") and here.get("pane") and here.get("pane") == addr.get("pane"):
        return {
            "sent": False,
            "via": "",
            "detail": "the Orchestrator is the caller — it already has the record",
        }
    template, source = resolve_template(env, backend)
    if not template:
        return {
            "sent": False,
            "via": "",
            "detail": f"no notify command for {backend or 'this backend'} — "
            "set agents.notify or ask the user",
        }
    session = str(addr.get("session") or "")
    if "{session}" in template and not session:
        return {
            "sent": False,
            "via": "",
            "detail": f"{backend} session is not recorded — re-run `rh resume` "
            "inside the pane",
        }
    pane = str(addr.get("pane"))
    if backend == "tmux" and _shell_in_pane(pane):
        return {
            "sent": False,
            "via": "",
            "detail": f"{pane} is a shell, not an agent — refusing to type into it",
        }
    values = {
        "orchestrator": shlex.quote(pane),
        "pane": shlex.quote(pane),
        "session": shlex.quote(session),
        "backend": backend,
        "name": str(rec.get("name") or ""),
        "role": str(rec.get("role") or ""),
        "state": str(rec.get("state") or ""),
        "outcome": str(rec.get("outcome") or ""),
        "report": str(rec.get("report") or ""),
        "message": shlex.quote(message(rec)),
        "root": shlex.quote(str(root)),
        "project": str((env.get("project") or {}).get("name") or ""),
    }
    notes: list[str] = []
    command = substitute(template, values, notes)
    if notes:
        # A typo would be typed into the pane as a literal {placeholder}.
        return {"sent": False, "via": source, "detail": "; ".join(notes)}
    try:
        proc = subprocess.run(
            command,
            shell=True,
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"sent": False, "via": source, "detail": f"{command}: {exc}"}
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "no output").strip()[:200]
        return {"sent": False, "via": source, "detail": f"{command}: {err}"}
    return {"sent": True, "via": source, "detail": command}


def _shell_in_pane(pane: str) -> bool:
    """True when the tmux pane runs a shell — typing an agent message there runs it."""
    if not shutil.which("tmux"):
        return False
    try:
        proc = subprocess.run(
            ["tmux", "display-message", "-p", "-t", pane, "#{pane_current_command}"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    name = os.path.basename(proc.stdout.strip()) if proc.returncode == 0 else ""
    return name in SHELLS
