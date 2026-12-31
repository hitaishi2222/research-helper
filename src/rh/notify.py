"""Orchestrator notification — the CLI tells the Orchestrator a pane reported.

Two signals, one truth. `rh agent done` always writes
`.rh/agents/<name>.json` (pull: `rh agent status` / `rh agent wait`). When the
Orchestrator's pane is known, it also sends one short line into that pane
(push), so a finished agent does not look like a spinner until the user notices.

The address is written by `rh resume` from the pane it runs in
(`.rh/orchestrator.json`): `HERDR_PANE_ID`, `TUIOS_PANE_ID` or `TMUX_PANE`,
plus the session when that backend needs one. It records the pane of the
**configured** `agents.backend`, in that backend's own form — a tuios pane is
stored as the short id its commands accept (`82c565ca`), not as a herdr
`w…:p…` wrapper — because a host that runs one backend inside another sets both
environment variables. The send command is data, like `agents.spawn`:
`agents.notify` in env.json, else `backends.<backend>.notify` in harnesses.json.
A backend with no send primitive (a plain terminal, or a detached agent with no
recorded pane) leaves the state file as the only signal; it is never guessed at,
and nothing is typed into a pane we did not address.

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
import re
import shlex
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from . import agentstate, config, paths
from .spawn import substitute

SHELLS = {"sh", "bash", "zsh", "fish", "dash", "ksh", "nu", "xonsh", "tmux"}
BACKENDS = ("herdr", "tuios", "tmux")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def address_file(root: Path) -> Path:
    return paths.rh_dir(root) / "orchestrator.json"


def _short_tuios(pane: str) -> str:
    """The id tuios commands address: `82c565ca` from the pane's UUID."""
    uuid = re.fullmatch(r"[0-9a-f-]{36}", pane.lower())
    return pane.split("-", 1)[0] if uuid else pane


def _detect_one(backend: str) -> dict | None:
    if backend == "herdr":
        pane = os.environ.get("HERDR_PANE_ID")
        if pane:
            return {
                "backend": "herdr",
                "pane": pane,
                "session": os.environ.get("HERDR_SESSION", ""),
            }
    elif backend == "tuios":
        pane = os.environ.get("TUIOS_PANE_ID")
        if pane:
            return {
                "backend": "tuios",
                "pane": _short_tuios(pane),
                "session": os.environ.get("TUIOS_SESSION", ""),
            }
    elif backend == "tmux":
        pane = os.environ.get("TMUX_PANE")
        if pane:
            return {"backend": "tmux", "pane": pane, "session": _tmux_session()}
    return None


def detect(backend: str = "") -> dict | None:
    """The backend pane this process runs in, from its own environment.

    `backend` names the one to look for (the configured `agents.backend`), so a
    host that sets several ids records the pane its commands can address. Blank
    tries every backend, in the order the old records used.
    """
    backend = (backend or "").strip().lower()
    order = (backend,) if backend in BACKENDS else BACKENDS
    for name in order:
        addr = _detect_one(name)
        if addr:
            return addr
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


def record(root: Path, env: dict | None = None) -> dict | None:
    """Write `.rh/orchestrator.json` from the pane `rh resume` runs in."""
    env = env if env is not None else config.load_env(root)
    addr = detect(str((env.get("agents") or {}).get("backend") or ""))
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


def _resolve_template(env: dict, backend: str, own_key: str) -> tuple[str, str]:
    agents = env.get("agents") or {}
    own = str(agents.get(own_key) or "").strip()
    if own:
        return own, f"agents.{own_key}"
    configured = str(agents.get("backend") or "").strip().lower()
    target = backend or (configured if configured in BACKENDS else "")
    spec = config.load_backends().get(target) or {}
    shipped = str(spec.get(own_key) or "").strip()
    return shipped, f"backends.{target}.{own_key}" if shipped else ""


def resolve_template(env: dict, backend: str) -> tuple[str, str]:
    """(notify template, source) — `agents.notify`, else the configured backend's one."""
    return _resolve_template(env, backend, "notify")


def resolve_send_template(env: dict, backend: str) -> tuple[str, str]:
    """(steer template, source) — `agents.send`, else the configured backend's one."""
    return _resolve_template(env, backend, "send")


def message(rec: dict) -> str:
    """One line the Orchestrator reads at a glance, not a report."""
    name = str(rec.get("name") or "agent")
    outcome = str(rec.get("outcome") or rec.get("state") or "done")
    if outcome == "closed":
        return f"{name} closed with no report (rule 13)."
    if outcome == "ok":
        return f"{name} has completed its work."
    return f"{name} reported {outcome}."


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
    here = detect(backend) or {}
    # A detached agent inherited the Orchestrator's pane env; RH_AGENT marks it
    # as the agent, so the inherited pane id is not mistaken for the caller.
    if (
        not os.environ.get("RH_AGENT")
        and here.get("pane")
        and here.get("pane") == addr.get("pane")
    ):
        return {
            "sent": False,
            "via": "",
            "detail": "the Orchestrator is the caller — it already has the record",
        }
    template, source = resolve_template(env, backend)
    configured = str((env.get("agents") or {}).get("backend") or "").strip().lower()
    if (
        source.startswith("backends.")
        and configured in BACKENDS
        and backend != configured
    ):
        return {
            "sent": False,
            "via": source,
            "detail": f"the pane is recorded for {backend} but agents.backend is "
            f"{configured} — re-run `rh resume` inside the {configured} pane so "
            "the push has an address that backend can reach",
        }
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
        "role": str((rec or {}).get("role") or ""),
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


def send_to_agent(root: Path, env: dict, name: str, line: str) -> dict:
    """Steer a running agent pane with one line; never raises, never edits state.

    The command is data: `agents.send` in env.json, else `backends.<backend>.send`
    in harnesses.json. A blank template is refused with the placeholders to set,
    not guessed at with a hardcoded tmux command.
    """
    rec = agentstate.load(root, name)
    target = str(rec["name"]) if rec is not None else agentstate.clean_agent_name(name)
    text = " ".join(str(line).split())
    if not text:
        return {"sent": False, "via": "", "detail": "message must not be blank"}
    agents = env.get("agents") or {}
    backend = str(agents.get("backend") or "").strip().lower()
    template, source = resolve_send_template(env, backend)
    if not template:
        return {
            "sent": False,
            "via": "",
            "detail": "no send command configured — set agents.send in .rh/env.json "
            "with {name} and {message} placeholders "
            "(rh env set agents.send='<your backend send command> {name} {message}')",
        }
    addr = load(root) or {}
    session = (
        os.environ.get("TUIOS_SESSION")
        or os.environ.get("HERDR_SESSION")
        or str(addr.get("session") or "")
    )
    if "{session}" in template and not session:
        return {
            "sent": False,
            "via": "",
            "detail": f"{backend or 'this backend'} session is not recorded — "
            "run inside the configured backend pane",
        }
    if source == "backends.tmux.send" and _shell_in_pane(target):
        return {
            "sent": False,
            "via": "",
            "detail": f"{target} is a shell, not an agent — refusing to type into it",
        }
    values = {
        "name": shlex.quote(target),
        "agent_name": shlex.quote(target),
        "message": shlex.quote(text),
        "role": str((rec or {}).get("role") or ""),
        "backend": backend,
        "session": shlex.quote(session),
        "root": shlex.quote(str(root)),
        "project": str((env.get("project") or {}).get("name") or ""),
    }
    notes: list[str] = []
    command = substitute(template, values, notes)
    if notes:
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
    return {"sent": True, "via": source, "detail": command, "name": target}
