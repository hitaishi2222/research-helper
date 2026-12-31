"""Config + storage model — maps SKILL.md §2 onto .rh/.

`.rh/env.json` is the only config file (SKILL.md truth, read through `rh env`).
The Orchestrator's free-form environment notes live beside it in
`.rh/ENVIRONMENT.md` (phase 2) — a separate artifact, so config and prose never
share one file.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from . import paths, statusmd
from .tasks import TaskStore

DEFAULT_ENV: dict = {
    "agents": {
        "count": 1,
        "backend": "none",  # tmux | herdr | tuios | none — how the Orchestrator spawns parallel agents
        "cli": "",  # agent binary rh resume spawns (user-named)
        "skills": ["research-helper"],  # skills every spawned agent must read first
        "roles": {
            "orchestrator": {},
            "literature": {},
            "researcher": {},
            "reviewer": {},
            "critique": {},
            "writer": {},
            "graphiker": {},
        },
        # How an agent CLI is started — written by the user/Orchestrator in env.json.
        # `rh` never hardcodes a flag: it only substitutes placeholders.
        "commands": {
            "default": "",
            "orchestrator": "",
            "literature": "",
            "researcher": "",
            "reviewer": "",
            "critique": "",
            "writer": "",
            "graphiker": "",
        },
        "spawn": "",  # how `rh spawn` opens a parallel agent, e.g. tmux new-window … {command}
        "notify": "",  # how `rh agent done` tells the Orchestrator's pane, e.g. tmux send-keys -t {orchestrator} {message} Enter
        "send": "",  # how `rh agent send` steers an agent, e.g. tmux send-keys -t {name} {message} Enter
        "shell": "",  # user's shell for `rh spawn terminal` (blank = $SHELL, else sh)
        "split": "",  # pane layout for `rh spawn` pane mode: vertical|horizontal|window
        "planners": {"models": [{}, {}], "max_rounds": 0},
    },
    "literature": {
        "ref_manager": "none",  # zot | bibtex | none
        "library": "none",  # PDF library / arXiv download tool: papr | zot | none
        "reading": "pdftotext",  # lit | pdftotext | images
        "paywall": "ask_user",  # ask_user | skip
        "search": "crw",  # crw | agent-browser | obscura | <binary>
    },
    "project": {
        "name": "",
        "git": False,
        # how the manuscript/report is authored and typeset: markdown | typst | latex
        "manuscript": "markdown",
        # what the project delivers (phase 8): manuscript | report | presentation | notes | letter | other
        "deliverable": "manuscript",
        # source file when deliverable=other (ignored otherwise)
        "deliverable_file": "",
        # the software this project actually runs: [{name, version, note}]
        "environment": [],
    },
    "gates": {"user_approves_plan": True, "critique_veto": True},
}

AGENT_BACKENDS = ("tmux", "herdr", "tuios", "none")

# Every value a result multiplies is either confirmed (with who/when) or assumed.
INPUT_STATES = ("confirmed", "assumed")
ASSUMED_RULE = 16
AGENT_SPLITS = ("vertical", "horizontal", "window")
PAYWALL_POLICIES = ("ask_user", "skip")
MANUSCRIPT_FORMATS = ("markdown", "typst", "latex")
FORMAT_EXTS = {"markdown": ".md", "typst": ".typ", "latex": ".tex"}
# The deliverable kind is orthogonal to the format above: phase 8 writes whatever
# the user asked for, typeset per project.manuscript (markdown-only kinds excepted).
DELIVERABLE_KINDS = ("manuscript", "report", "presentation", "notes", "letter", "other")
DELIVERABLE_STEMS = {
    "manuscript": "MANUSCRIPT",
    "report": "REPORT",
    "presentation": "SLIDES",
    "notes": "NOTES",
    "letter": "LETTER",
}
DELIVERABLE_MD_ONLY = ("presentation", "notes")
LAYOUT_KINDS = ("manuscript", "report", "presentation")

# dotted key -> (type, choices, help) — drives `rh env set` and docs
ENV_SCHEMA: list[tuple[str, str, tuple, str]] = [
    ("agents.count", "int", (1, 2, 3, 4), "how many agents may run at once, 1..4"),
    (
        "agents.backend",
        "str",
        AGENT_BACKENDS,
        "tmux | herdr | tuios | none — how the Orchestrator spawns parallel agents (rh resume always runs inline)",
    ),
    (
        "agents.cli",
        "str",
        (),
        "agent binary the harness spawns, e.g. opencode (rh resume)",
    ),
    (
        "agents.skills",
        "list",
        (),
        "skills every spawned agent must read first, comma-separated",
    ),
    (
        "agents.commands.default",
        "str",
        (),
        "launch command used for any role without its own; placeholders {model} {thinking} {skills} {skills:list} {prompt} {agent_file} {agent_name} — written by the user/Orchestrator, never invented by rh; Pi discovers ~/.agents/skills itself, so no bare `--skill` name",
    ),
    (
        "agents.commands.orchestrator",
        "str",
        (),
        "launch command `rh resume` execs (model + thinking level live here), e.g. pi --model {model} --thinking {thinking} --append-system-prompt {agent_file} {prompt} — no `--skill` for the orchestrator, it needs every skill to assign them",
    ),
    (
        "agents.spawn",
        "str",
        (),
        "how `rh spawn` opens a parallel agent (blank = detached process + .rh/logs/ log), e.g. tmux new-window -n {agent_name} -c {root} {command}",
    ),
    (
        "agents.notify",
        "str",
        (),
        "how `rh agent done` sends the completion line to the Orchestrator's pane (blank = the backend's shipped command in harnesses.json); placeholders {orchestrator} {session} {message} {name} {role} {outcome} {report} {backend} {root} {project}",
    ),
    (
        "agents.send",
        "str",
        (),
        "how `rh agent send` steers an agent (blank = the backend's shipped command in harnesses.json); placeholders {name} {message} {role} {session} {backend} {root} {project}",
    ),
    (
        "agents.shell",
        "str",
        (),
        "user's shell for `rh spawn terminal` (blank = $SHELL, else sh), e.g. fish",
    ),
    (
        "agents.split",
        "str",
        AGENT_SPLITS,
        "pane layout for `rh spawn` pane mode: vertical | horizontal | window (new workspace/window)",
    ),
    (
        "agents.roles.orchestrator",
        "dict",
        (),
        'provider+model(+thinking), e.g. \'{"provider":"pi","model":"glm-5","thinking":"high"}\' or pi/glm-5',
    ),
    (
        "agents.roles.literature",
        "dict",
        (),
        "provider+model(+thinking) for the Literature role",
    ),
    (
        "agents.roles.researcher",
        "dict",
        (),
        "provider+model(+thinking) for the Researcher role",
    ),
    (
        "agents.roles.reviewer",
        "dict",
        (),
        "provider+model(+thinking) for the Reviewer role",
    ),
    (
        "agents.roles.critique",
        "dict",
        (),
        "provider+model(+thinking) for the Critique role",
    ),
    (
        "agents.roles.writer",
        "dict",
        (),
        "provider+model(+thinking) for the Writer role",
    ),
    (
        "agents.roles.graphiker",
        "dict",
        (),
        "provider+model(+thinking) for the Graphiker role (figures, plots, diagrams)",
    ),
    (
        "agents.planners.models",
        "list",
        ("none",),
        "planner models — `none` (or `0`) means no planner is configured and **the user "
        "plans**; phase 4 is then user-authored + user approval",
    ),
    (
        "agents.planners.models.0",
        "dict",
        (),
        "planner 1 model (must differ from planner 2)",
    ),
    (
        "agents.planners.models.1",
        "dict",
        (),
        "planner 2 model",
    ),
    (
        "agents.planners.max_rounds",
        "int",
        (0, 1, 2, 3, 5),
        "0 = cap at 3 rounds, then escalate",
    ),
    (
        "project.manuscript",
        "str",
        MANUSCRIPT_FORMATS,
        "how the write-up is typeset: markdown (MANUSCRIPT.md), typst (MANUSCRIPT.typ) "
        "or latex (MANUSCRIPT.tex); the Writer follows the venue's structure either way",
    ),
    (
        "project.deliverable",
        "str",
        DELIVERABLE_KINDS,
        "what phase 8 delivers: manuscript | report | presentation (SLIDES.md) | "
        "notes (NOTES.md) | letter | other (project.deliverable_file) — ask the user, "
        "never default a talk to a manuscript",
    ),
    (
        "project.deliverable_file",
        "str",
        (),
        "source file when project.deliverable=other, e.g. PROPOSAL.md (required then, ignored otherwise)",
    ),
    (
        "project.environment",
        "list",
        (),
        "project environment: JSON list of {name, version, note, state?} — the software this "
        "project actually runs; printed by `rh env show`, cited by Methods (state defaults to confirmed)",
    ),
    (
        "project.inputs",
        "list",
        (),
        "inputs a result multiplies: JSON list of {name, value, note, state, who, when} — "
        "state is confirmed|assumed, and confirmed needs who+when; an assumed input may not "
        "appear in a claim until confirmed or waived (rule 16)",
    ),
    (
        "literature.ref_manager",
        "str",
        (),
        "reference manager the user names (e.g. zot, bibtex, none)",
    ),
    (
        "literature.reading",
        "str",
        (),
        "reader the user names (e.g. lit, pdftotext, images)",
    ),
    (
        "literature.library",
        "str",
        (),
        "PDF library / arXiv download tool the user names (e.g. papr, zot, none) — "
        "papr is a TUI: library, arXiv download, manuscript",
    ),
    (
        "literature.paywall",
        "str",
        PAYWALL_POLICIES,
        "ask_user | skip (proceed without paper)",
    ),
    (
        "literature.search",
        "str",
        (),
        "search tool the user names (e.g. crw, agent-browser, any binary)",
    ),
    (
        "project.name",
        "str",
        (),
        "the project's name — a label in prompts and status (blank = not named yet)",
    ),
    (
        "project.git",
        "bool",
        (True, False),
        "true only if the project is already a repo",
    ),
    (
        "gates.user_approves_plan",
        "bool",
        (True, False),
        "user approves PLAN.md before implementation",
    ),
    (
        "gates.critique_veto",
        "bool",
        (True, False),
        "Critique can veto the critique gate",
    ),
]

# Keys `rh env set` accepts beyond the static table above (any role name works,
# so `agents.commands.<whoever>` and `agents.roles.<whoever>.model` are settable
# without rh knowing the role ahead of time).
ENV_PATTERNS: list[tuple[re.Pattern, str, str, str]] = [
    (
        re.compile(r"^agents\.commands\.[a-z0-9_-]+$"),
        "str",
        "agents.commands.<role>",
        "launch command for that role (placeholders {model} {thinking} {skills} {prompt})",
    ),
    (
        re.compile(r"^agents\.roles\.[a-z0-9_-]+\.(provider|model|thinking)$"),
        "str",
        "agents.roles.<role>.provider|model|thinking",
        "one field of a role's model",
    ),
    (
        re.compile(r"^agents\.roles\.[a-z0-9_-]+$"),
        "dict",
        "agents.roles.<role>",
        "provider+model(+thinking) for a role, e.g. pi/glm-5 or a JSON object",
    ),
]


# Renamed keys, still accepted so old notes and scripts keep working.
KEY_ALIASES = {"project.slug": "project.name"}


def resolve_key(key: str) -> str:
    """Map a renamed key to its current spelling (`project.slug` → `project.name`)."""
    return KEY_ALIASES.get(key, key)


def schema_for(key: str) -> tuple[str, str, tuple, str] | None:
    """(key, kind, choices, help) for a settable key — static table first, then patterns."""
    key = resolve_key(key)
    for entry in ENV_SCHEMA:
        if entry[0] == key:
            return entry
    for pattern, kind, _label, help_text in ENV_PATTERNS:
        if pattern.match(key):
            return (key, kind, (), help_text)
    return None


class ConfigError(RuntimeError):
    pass


def deep_merge(base: dict, override: dict) -> dict:
    """Merge `override` over a *copy* of `base`.

    Deep copies on purpose: callers mutate the result (`env set`, the init
    questionnaire), and sharing nested dicts with DEFAULT_ENV would edit the
    process-wide defaults for everything that runs afterwards.
    """
    out = copy.deepcopy(base)
    for k, v in override.items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def get_nested(d: dict, dotted: str):
    cur = d
    for part in dotted.split("."):
        if isinstance(cur, list):
            cur = cur[int(part)]
        elif isinstance(cur, dict):
            cur = cur[part]
        else:
            raise KeyError(dotted)
    return cur


def set_nested(d: dict, dotted: str, value) -> None:
    parts = dotted.split(".")
    cur = d
    for part in parts[:-1]:
        if isinstance(cur, list):
            cur = cur[int(part)]
        else:
            nxt = cur.get(part)
            if not isinstance(nxt, (dict, list)):
                nxt = []
                cur[part] = nxt
            cur = nxt
    last = parts[-1]
    if isinstance(cur, list):
        cur[int(last)] = value
    else:
        cur[last] = value


def coerce_value(raw: str, kind: str, key: str = ""):
    raw = raw.strip()
    if kind == "int":
        return int(raw)
    if kind == "list":
        # `none` / `0` / `[]` on the planners list means nobody is configured to plan:
        # the user is the planner (SKILL.md §3 phase 4 waived).
        if key.endswith("planners.models") and raw.lower() in ("none", "0", "[]", "-"):
            return []
        if raw.startswith("["):
            v = json.loads(raw)
            if not isinstance(v, list):
                raise ValueError(f"expected JSON list, got {raw!r}")
            if any(isinstance(x, dict) for x in v):
                return v  # object entries (e.g. a project tool) pass through untouched
            return [str(x).strip() for x in v if str(x).strip()]
        return [x.strip() for x in raw.split(",") if x.strip()]
    if kind == "bool":
        if raw.lower() in ("true", "yes", "1", "on"):
            return True
        if raw.lower() in ("false", "no", "0", "off"):
            return False
        raise ValueError(f"expected true/false, got {raw!r}")
    if kind == "dict":
        try:
            v = json.loads(raw)
        except json.JSONDecodeError:
            # allow "provider/model" shorthand
            if "/" in raw:
                provider, model = raw.split("/", 1)
                return {"provider": provider, "model": model}
            raise ValueError(f"expected JSON object or provider/model, got {raw!r}")
        if not isinstance(v, dict):
            raise ValueError(f"expected JSON object, got {raw!r}")
        return v
    return raw


def deliverable_kind(env: dict) -> str:
    """The configured deliverable kind; anything unrecognized falls back to manuscript."""
    kind = (
        str((env.get("project") or {}).get("deliverable") or "manuscript")
        .strip()
        .lower()
    )
    return kind if kind in DELIVERABLE_KINDS else "manuscript"


def deliverable_stem(env: dict) -> str:
    """Source-file stem for the kind (`""` for other: the file is configured verbatim)."""
    return DELIVERABLE_STEMS.get(deliverable_kind(env), "MANUSCRIPT")


def deliverable_filename(env: dict) -> str:
    """The phase-8 source file name for this config (no directory)."""
    project = env.get("project") or {}
    kind = deliverable_kind(env)
    if kind == "other":
        return str(project.get("deliverable_file") or "").strip()
    if kind in DELIVERABLE_MD_ONLY:
        return f"{DELIVERABLE_STEMS[kind]}.md"
    fmt = str(project.get("manuscript") or "markdown").strip().lower()
    return f"{DELIVERABLE_STEMS[kind]}{FORMAT_EXTS.get(fmt, '.md')}"


def deliverable_format_for(env: dict, filename: str) -> str:
    """Evidence-line grammar for a deliverable source, by its suffix."""
    if filename.endswith(".typ"):
        return "typst"
    if filename.endswith(".tex"):
        return "latex"
    return "markdown"


def layout_expected(env: dict) -> bool:
    """OUTPUT_LAYOUT.md is expected only where a layout shapes the output."""
    return deliverable_kind(env) in LAYOUT_KINDS


def verify_gated(env: dict) -> bool:
    """The phase-8 `rh verify --strict` gate applies except to working notes."""
    return deliverable_kind(env) != "notes"


def planner_models(env: dict) -> list[dict]:
    """The configured planner models — entries that are not model objects are ignored."""
    models = ((env.get("agents") or {}).get("planners") or {}).get("models") or []
    return [m for m in models if isinstance(m, dict) and m]


def user_plans(env: dict) -> bool:
    """True when no planner is configured, i.e. **the user is the planner**.

    `agents.planners.models` empty (`[]`, or set with `none` / `0`) means phase 4 is
    user-authored: the user writes PLAN.md, the Orchestrator reconciles it, the user
    approves it. `rh tasks phase`, `rh doctor`, `rh env show` and `rh info PLAN.md` say so.
    """
    return not planner_models(env)


def validate(env: dict) -> list[str]:
    """Return list of problems (empty = valid)."""
    problems = []
    try:
        count = env["agents"]["count"]
        if count not in (1, 2, 3, 4):
            problems.append(f"agents.count must be 1..4, got {count!r}")
    except KeyError:
        problems.append("agents.count is missing")
    backend = env.get("agents", {}).get("backend")
    if backend not in AGENT_BACKENDS:
        problems.append(
            f"agents.backend must be one of {AGENT_BACKENDS}, got {backend!r}"
        )
    planners = env.get("agents", {}).get("planners", {}).get("models", [])
    if not isinstance(planners, list):
        problems.append(f"agents.planners.models must be a list, got {planners!r}")
    elif any(not isinstance(m, dict) for m in planners):
        problems.append(
            "agents.planners.models holds something that is not a model object — "
            "use `none` for 'the user plans' (writes `[]`)"
        )
    elif (
        len(planners) >= 2
        and planners[0]
        and planners[1]
        and planners[0] == planners[1]
    ):
        problems.append("agents.planners.models must be two different models")
    tools = env.get("project", {}).get("environment", [])
    if not isinstance(tools, list):
        problems.append(f"project.environment must be a list, got {tools!r}")
    else:
        for i, tool in enumerate(tools):
            if not isinstance(tool, dict) or not str(tool.get("name", "")).strip():
                problems.append(
                    f"project.environment[{i}] must be an object with a name — "
                    'e.g. {"name": "numpy", "version": "2.3.5", "note": "arrays"}'
                )
                continue
            state = str(tool.get("state") or "confirmed").strip().lower()
            if state not in INPUT_STATES:
                problems.append(
                    f"project.environment[{i}].state must be confirmed or assumed, got {state!r}"
                )
    inputs = env.get("project", {}).get("inputs", [])
    if not isinstance(inputs, list):
        problems.append(f"project.inputs must be a list, got {inputs!r}")
    else:
        for i, item in enumerate(inputs):
            if not isinstance(item, dict) or not str(item.get("name", "")).strip():
                problems.append(
                    f"project.inputs[{i}] must be an object with a name — "
                    'e.g. {"name": "laser power", "value": "12 mW", "state": "assumed"}'
                )
                continue
            if not str(item.get("value", "")).strip():
                problems.append(f"project.inputs[{i}] ({item['name']}) has no value")
            state = str(item.get("state") or "").strip().lower()
            if state not in INPUT_STATES:
                problems.append(
                    f"project.inputs[{i}] ({item['name']}).state must be confirmed or "
                    f"assumed, got {state!r}"
                )
            elif state == "confirmed" and not (
                str(item.get("who") or "").strip()
                and str(item.get("when") or "").strip()
            ):
                problems.append(
                    f"project.inputs[{i}] ({item['name']}) is confirmed without who/when — "
                    "name who confirmed it and when, or record it as assumed"
                )
    manuscript = (
        str(env.get("project", {}).get("manuscript") or "markdown").strip().lower()
    )
    if manuscript not in MANUSCRIPT_FORMATS:
        problems.append(
            f"project.manuscript must be one of {MANUSCRIPT_FORMATS}, got {manuscript!r}"
        )
    deliverable = (
        str((env.get("project") or {}).get("deliverable") or "manuscript")
        .strip()
        .lower()
    )
    if deliverable not in DELIVERABLE_KINDS:
        problems.append(
            f"project.deliverable must be one of {DELIVERABLE_KINDS}, got {deliverable!r}"
        )
    deliverable_file = (env.get("project") or {}).get("deliverable_file", "")
    if deliverable_file is not None and not isinstance(deliverable_file, str):
        problems.append("project.deliverable_file must be a string")
    elif deliverable == "other" and not str(deliverable_file or "").strip():
        problems.append(
            "project.deliverable=other needs project.deliverable_file "
            "(the source file, e.g. PROPOSAL.md)"
        )
    name = env.get("project", {}).get("name", "")
    if name is not None and not isinstance(name, str):
        problems.append(f"project.name must be a string, got {name!r}")
    elif isinstance(name, str) and "\n" in name:
        problems.append("project.name must be a single line")
    lit = env.get("literature", {})
    # tool names are whatever the user names — never restricted to a known list
    for key in ("ref_manager", "library", "reading", "search"):
        val = lit.get(key)
        if not isinstance(val, str) or not val.strip():
            problems.append(
                f"literature.{key} must be a non-empty tool/method name, got {val!r}"
            )
    paywall = lit.get("paywall")
    if paywall not in PAYWALL_POLICIES:
        problems.append(
            f"literature.paywall must be one of {PAYWALL_POLICIES}, got {paywall!r}"
        )
    orch = env.get("agents", {}).get("roles", {}).get("orchestrator", {})
    if orch and (not isinstance(orch, dict) or not orch):
        problems.append("agents.roles.orchestrator must be a model object")
    skills = env.get("agents", {}).get("skills")
    if not isinstance(skills, list) or not all(
        isinstance(s, str) and s.strip() for s in skills
    ):
        problems.append(
            'agents.skills must be a list of skill names, e.g. ["research-helper"]'
        )
    agents = env.get("agents", {}) or {}
    commands = agents.get("commands")
    if commands is not None and not isinstance(commands, dict):
        problems.append(
            "agents.commands must be an object of role -> launch command string"
        )
    elif isinstance(commands, dict):
        import shlex

        for name, template in commands.items():
            if not isinstance(template, str):
                problems.append(
                    f"agents.commands.{name} must be a string command template"
                )
            elif not template.strip():
                continue
            else:
                # Validate at `rh env set` time, not only at spawn time.
                try:
                    shlex.split(template)
                except ValueError as exc:
                    problems.append(
                        f"agents.commands.{name} is not shell-splittable: {exc}"
                    )
                if (
                    "{agent_file}" not in template
                    and "{agent_file_contents}" not in template
                ):
                    problems.append(
                        f"agents.commands.{name} missing {{agent_file}} — role file not wired into the harness system prompt "
                        "(write it in .rh/env.json for the harness in use; see examples/envs/*.sh)"
                    )
                if "{prompt}" not in template and "{prompt_file}" not in template:
                    problems.append(
                        f"agents.commands.{name} missing {{prompt}}/{{prompt_file}} — session instructions have nowhere to go"
                    )
    spawn_template = agents.get("spawn")
    if spawn_template is not None and not isinstance(spawn_template, str):
        problems.append(
            "agents.spawn must be a string command template (blank = background process)"
        )
    notify_template = agents.get("notify")
    if notify_template is not None and not isinstance(notify_template, str):
        problems.append("agents.notify must be a string command template")
    send_template = agents.get("send")
    if send_template is not None and not isinstance(send_template, str):
        problems.append("agents.send must be a string command template")
    shell = agents.get("shell")
    if shell is not None and not isinstance(shell, str):
        problems.append("agents.shell must be a string shell name or path")
    split = agents.get("split")
    if split not in ("",) + AGENT_SPLITS:
        problems.append(
            f"agents.split must be one of {AGENT_SPLITS} or blank, got {split!r}"
        )
    return problems


# --- env.json (config) + ENVIRONMENT.md (notes) --------------------------------

ENV_FENCE = re.compile(r"```jsonc?\n(.*?)```", re.DOTALL)


def environment_notes(root: Path) -> str:
    """The Orchestrator's phase-2 environment notes (`.rh/ENVIRONMENT.md`).

    Read leniently: one odd byte must never take the checklist down, and an
    unreadable record is treated as missing.
    """
    try:
        return (
            paths.environment_md(root)
            .read_text(encoding="utf-8", errors="replace")
            .strip("\n")
        )
    except OSError:
        return ""


def _legacy_env_md(root: Path) -> Path | None:
    """A pre-0.2 ENV.md to fold into env.json + ENVIRONMENT.md, if any."""
    if not paths.rh_dir(root).is_dir():
        return None
    for cand in (paths.rh_dir(root) / "ENV.md", root / "ENV.md"):
        if cand.is_file():
            return cand
    return None


def migrate_legacy_env_md(root: Path) -> Path | None:
    """Move an old ENV.md into env.json + ENVIRONMENT.md, archiving the markdown.

    The copy to `.rh/.bak/<timestamp>/` happens before the removal, so the
    user's notes are never lost. Returns the archive path (None when clean).
    """
    legacy = _legacy_env_md(root)
    if legacy is None:
        return None
    text = legacy.read_text(encoding="utf-8")
    m = ENV_FENCE.search(text)
    block = None
    if m:
        try:
            block = json.loads(m.group(1))
        except json.JSONDecodeError:
            block = None
    if isinstance(block, dict) and not paths.env_json(root).exists():
        config_file = paths.env_json(root)
        config_file.parent.mkdir(parents=True, exist_ok=True)
        config_file.write_text(
            json.dumps(block, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    tail = text[m.end() :].strip() if m else ""
    notes = paths.environment_md(root)
    if tail and not notes.exists():
        notes.parent.mkdir(parents=True, exist_ok=True)
        notes.write_text(tail + "\n", encoding="utf-8")
    archived = paths.backup_file(root, legacy)
    legacy.unlink()
    return archived


def _migrate(env: dict) -> dict:
    """Read the old `project.slug` key as `project.name` (renamed in 0.2).

    In memory only: the next `rh env set` writes the new key and the old one
    disappears on the next write.
    """
    project = env.get("project")
    if isinstance(project, dict) and "slug" in project:
        old = project.pop("slug")
        if not project.get("name"):  # a merged default name is empty, not a real name
            project["name"] = old or ""
    return env


def load_env(root: Path) -> dict:
    """Load effective config from `.rh/env.json`, else the defaults."""
    migrate_legacy_env_md(root)
    config_file = paths.env_json(root)
    if config_file.exists():
        try:
            data = json.loads(config_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return _migrate(deep_merge(DEFAULT_ENV, data))
        except (OSError, json.JSONDecodeError):
            pass
    return deep_merge(DEFAULT_ENV, {})


def save_env(root: Path, env: dict) -> None:
    """Write `.rh/env.json` — the single config file (`rh env set` is the interface)."""
    config_file = paths.env_json(root)
    config_file.parent.mkdir(parents=True, exist_ok=True)
    config_file.write_text(
        json.dumps(env, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def harness_names() -> list[str]:
    """Harnesses `rh init` can offer a start template for (data, not code)."""
    return sorted(load_harnesses())


def _harness_data() -> dict:
    """The whole `harnesses.json` (agent harnesses + backend pane templates)."""
    from importlib import resources

    try:
        raw = (
            resources.files("rh").joinpath("harnesses.json").read_text(encoding="utf-8")
        )
        data = json.loads(raw)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def load_harnesses() -> dict:
    """Agent CLI start templates, keyed by harness name (the `backends` key is not one)."""
    return {
        k: v
        for k, v in _harness_data().items()
        if k != "backends" and isinstance(v, dict)
    }


def load_backends() -> dict:
    """Pane templates per backend: {name: {bin, spawn}} — data, never code."""
    backends = _harness_data().get("backends")
    if not isinstance(backends, dict):
        return {}
    return {k: v for k, v in backends.items() if isinstance(v, dict)}


def apply_backend(env: dict, name: str) -> bool:
    """Fill a blank `agents.spawn` from the backend's pane template.

    Like `apply_harness`: a template the user already wrote is never replaced,
    and an unknown or blank backend leaves the config untouched. Returns True
    when a template was known.
    """
    spec = load_backends().get((name or "").strip().lower())
    if not isinstance(spec, dict) or not str(spec.get("spawn") or "").strip():
        return False
    agents = env.get("agents")
    if not isinstance(agents, dict):
        agents = env["agents"] = {}
    if not str(agents.get("spawn") or "").strip():
        agents["spawn"] = spec["spawn"]
    return True


def apply_harness(env: dict, name: str) -> bool:
    """Fill the launch command the user chose at `rh init` (only where still blank).

    The flags live in `harnesses.json` (data), never in Python: `rh` still hardcodes
    no agent flag. Returns True when a template was known and applied.
    """
    spec = load_harnesses().get((name or "").strip().lower())
    if not isinstance(spec, dict):
        return False
    agents = env.get("agents")
    if not isinstance(agents, dict):
        agents = env["agents"] = {}
    if not agents.get("cli"):
        agents["cli"] = spec.get("cli", "")
    commands = agents.get("commands")
    if not isinstance(commands, dict):
        commands = agents["commands"] = {}
    for role, template in (spec.get("commands") or {}).items():
        if not str(commands.get(role) or "").strip():
            commands[role] = template
    return True


def refresh_harness(env: dict, name: str) -> list[str]:
    """Replace shipped commands the user never edited with the current template.

    A command that still equals a `legacy_commands` entry from `harnesses.json`
    is ours, not the user's, so an upgrade may fix it (the 0.2.7 pi template
    dropped a bare `--skill {skills}` that Pi read as a relative path). A
    hand-written command never matches and is never touched. Returns the roles
    whose command was refreshed.
    """
    refreshed = legacy_harness_roles(env, name)
    spec = load_harnesses().get((name or "").strip().lower())
    if not refreshed or not isinstance(spec, dict):
        return []
    commands = (env.get("agents") or {}).get("commands")
    if not isinstance(commands, dict):
        return []
    shipped = spec.get("commands") or {}
    fallback = str(shipped.get("default") or "").strip()
    for role in refreshed:
        template = str(shipped.get(role) or fallback).strip()
        if template:
            commands[role] = template
    return refreshed


def legacy_harness_roles(env: dict, name: str) -> list[str]:
    """Roles whose command still equals a shipped template this release replaced."""
    spec = load_harnesses().get((name or "").strip().lower())
    if not isinstance(spec, dict):
        return []
    legacy = {
        str(t).strip() for t in (spec.get("legacy_commands") or []) if str(t).strip()
    }
    commands = (env.get("agents") or {}).get("commands")
    if not legacy or not isinstance(commands, dict):
        return []
    shipped = spec.get("commands") or {}
    fallback = str(shipped.get("default") or "").strip()
    return [
        role
        for role, command in commands.items()
        if str(command or "").strip() in legacy
        and str(shipped.get(role) or fallback).strip()
    ]


def harness_auto_skills(binary: str) -> bool:
    """True when the named CLI discovers skills itself, so no `--skill` is needed."""
    binary = (binary or "").strip().lower()
    for spec in load_harnesses().values():
        if str(spec.get("cli") or "").strip().lower() == binary:
            return bool(spec.get("skills_discovered"))
    return False


def config_complete(env: dict) -> bool:
    """Phase-0 exit gate (SKILL.md §3): the block parses and no validate() problems.

    Never use this alone — defaults pass validation with no env.json on disk.
    Gate on config_written() for "did the user actually configure the project".
    """
    return not validate(env)


def config_written(root: Path) -> bool:
    """True only if `.rh/env.json` exists and holds a JSON object.

    This is the phase-0 exit gate: the file was written (rh env set / init),
    so it is user-confirmed config, not silent defaults.
    """
    config_file = paths.env_json(root)
    if not config_file.is_file():
        return False
    try:
        return isinstance(json.loads(config_file.read_text(encoding="utf-8")), dict)
    except (OSError, json.JSONDecodeError):
        return False


def assumed_inputs(env: dict) -> list[dict]:
    """`project.inputs` entries still recorded as assumed (the ones that block a claim)."""
    items = (env.get("project") or {}).get("inputs") or []
    if not isinstance(items, list):
        return []
    return [
        item
        for item in items
        if isinstance(item, dict) and str(item.get("state") or "").lower() == "assumed"
    ]


def input_warnings(root: Path, env: dict | None = None) -> list[str]:
    """Advisory warnings for assumed inputs, unless rule 16 is waived in STATUS.md."""
    env = env if env is not None else load_env(root)
    assumed = assumed_inputs(env)
    if not assumed:
        return []
    try:
        status_text = paths.artifact_read_path(root, "STATUS.md").read_text(
            encoding="utf-8", errors="replace"
        )
    except OSError:
        status_text = ""
    if ASSUMED_RULE in statusmd.waivers(status_text):
        return []
    names = ", ".join(str(item.get("name") or "?") for item in assumed)
    return [
        f"assumed input(s) (rule {ASSUMED_RULE}): {names} — confirm each with who/when, or "
        "waive rule 16 in STATUS.md; a claim may not rest on an assumed value"
    ]


DATA_RULE = 7


def data_warnings(root: Path) -> list[str]:
    """Provenance problems from `rh data check`, as gate warnings (capped).

    A result nobody registered, or one whose script/datasheet changed after it
    was produced, is a rule-7 defect — the phase-6 gate text says so, so the gate
    has to say it too.
    """
    from . import data as data_mod

    report = data_mod.DataStore(root).check()
    problems = list(report["problems"])
    problems += [
        f"{path}: no provenance — `rh data add {path} --script <file>`"
        for path in report["unregistered"]
    ]
    if not problems:
        return []
    shown = problems[:5]
    if len(problems) > len(shown):
        shown.append(f"... and {len(problems) - len(shown)} more — `rh data check`")
    return [f"data provenance (rule {DATA_RULE}): {p}" for p in shown]


def verify_warnings(root: Path, env: dict | None = None) -> list[str]:
    """A `rh verify` pass that no longer describes the deliverable.

    Phase 8's gate is `rh verify --strict`, and a pass is a statement about the
    bytes it read: editing the source afterwards leaves a stale pass behind, so
    the gate has to say that rather than trust a name in a report. Working
    notes (deliverable=notes) are not a claims document and are exempt.
    """
    from . import verify as verify_mod

    env = env if env is not None else load_env(root)
    if not verify_gated(env):
        return []
    path, _fmt = verify_mod.manuscript(root, env)
    if not path.is_file():
        return []
    old = verify_mod.stale(root, path)
    if old:
        return [
            f"`rh verify` passed on {old.get('when', '?')} but {path.name} changed since — "
            "re-run `rh verify --strict` (rule 7)"
        ]
    stale_paths = verify_mod.stale_files(root)
    if stale_paths:
        names = ", ".join(p.name for p in stale_paths[:3])
        if len(stale_paths) > 3:
            names += f" and {len(stale_paths) - 3} more"
        rec = verify_mod.record(root) or {}
        return [
            f"`rh verify` passed on {rec.get('when', '?')} but {names} changed since — "
            "re-run `rh verify --strict` (rule 7)"
        ]
    if verify_mod.record(root) is None or not verify_mod.covers(root, path):
        current = 0
        if paths.tasks_json(root).exists():
            current = TaskStore(root).current_phase()
        if current >= 8:
            return [
                f"no recorded `rh verify --strict` pass for {path.name} — the phase-8 gate "
                "is that run (rule 7)"
            ]
    return []


def phase_gate(root: Path, env: dict | None = None) -> dict:
    """Hard-gate check per SKILL.md §3 — warns when the pipeline was skipped.

    Returns {phase, ok, problems[], done[]}. done[i] is True only when phase i
    is *verified* by an artifact (or the phase after it was entered). The rail
    renders ✓ from done[], never from position alone.
    """
    env = env if env is not None else load_env(root)
    problems: list[str] = []
    current = (
        TaskStore(root).current_phase() if (paths.tasks_json(root)).exists() else 0
    )

    written = config_written(root)
    if not written:
        problems.append(
            "phase 0 CONFIG unfinished — no .rh/env.json with a parseable config object "
            "(run `rh env set KEY=VALUE ...`, then have the user confirm)"
        )
    elif not config_complete(env):
        problems.append(f"phase 0 CONFIG invalid: {validate(env)}")

    done = [False] * 10
    done[0] = written and not validate(env)
    problem = paths.artifact_read_path(root, "PROBLEM.md")
    done[1] = problem.exists() and problem.stat().st_size > 0
    if current >= 6 and not done[1]:
        problems.append("phase 1 INTAKE artifact missing: .rh/PROBLEM.md")
    done[2] = bool(environment_notes(root))
    if current >= 6 and not done[2]:
        problems.append(
            "phase 2 ENVIRONMENT artifact missing: have the Orchestrator "
            "interview the user and write .rh/ENVIRONMENT.md"
        )
    lit = paths.artifact_read_path(root, "LITERATURE.md")
    gaps = paths.artifact_read_path(root, "GAPS.md")
    done[3] = (lit.exists() and lit.stat().st_size > 0) or (
        gaps.exists() and gaps.stat().st_size > 0
    )
    if current >= 6 and not done[3]:
        problems.append(
            "phase 3 LITERATURE artifact missing: .rh/LITERATURE.md or .rh/GAPS.md (or user-agreed skip)"
        )
    plan = paths.artifact_read_path(root, "PLAN.md")
    done[4] = plan.exists() and plan.stat().st_size > 0
    if current >= 6 and not done[4]:
        problems.append(
            "phase 4 PLAN artifact missing: .rh/PLAN.md ("
            + (
                "user-authored + user approval"
                if user_plans(env)
                else "two planners + user approval"
            )
            + ")"
        )
    status = paths.artifact_read_path(root, "STATUS.md")
    done[5] = status.exists() and status.stat().st_size > 0
    if current >= 6 and not done[5]:
        problems.append("phase 5 STATE artifact missing: .rh/STATUS.md")
    for i in range(6, 10):
        done[i] = current > i
    # Phase 8's exit gate is `rh verify --strict` on the current bytes (or the
    # deliverable existing for notes); a verified deliverable closes phase 8 for
    # preflight while the board still sits in phase 8.
    if current >= 8:
        from . import verify as verify_mod

        vpath, _fmt = verify_mod.manuscript(root, env)
        if vpath.is_file() and vpath.stat().st_size > 0:
            if not verify_gated(env):
                done[8] = True
            else:
                done[8] = verify_mod.pass_current(root, vpath)
    # data provenance and assumed inputs are advisory warnings, never a phase jump:
    # every project starts with results it has not registered yet
    problems.extend(data_warnings(root))
    problems.extend(verify_warnings(root, env))
    problems.extend(input_warnings(root, env))
    # later phases may mark earlier ones done only via artifacts (already handled)
    return {"phase": current, "ok": not problems, "problems": problems, "done": done}
