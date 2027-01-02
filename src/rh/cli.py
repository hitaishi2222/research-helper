"""`rh` entry point.

Commands:
  rh init [--root DIR] [--force] [--clean] [--dry-run]
  rh env show | rh env set KEY=VALUE ... | rh env list
  rh add {note|literature|layout|gaps|problem|plan|status|manuscript} <heading|DOI> [-m BODY] [--file NAME]
  rh add log --role ROLE --title TITLE [-m BODY]
  rh add task TITLE [--id ID] [--phase N] [--owner ROLE] [--state S] [--verify CMD] [--deliverable FILE] [--subtask TEXT ...]
  rh search <query> [--max N]
  rh tasks [--phase N] [--state S] [--cancelled]   # the board (cancelled in one footer line)
  rh tasks set <id> [state] [--deliverable PATH] [--verify TEXT] [--owner ROLE] [--title TEXT]
  rh tasks info <id>      # one task or subtask in full (--json)
  rh tasks rm <id> [--force]   # remove a task (+subtasks) or one subtask
  rh tasks reorder <id> (--before|--after) <id>   # move a task inside its phase
  rh tasks phase [0-9]    # show the current phase + its exit gate, or set it (gated)
  rh status [--json]
  rh workflow [--tools] [--png|--svg] [--no-render]
  rh resume / rh -r       # exec the orchestrator (model + thinking from .rh/env.json) here
  rh spawn <role> [prompt] ...   # open another role agent with the env.json command
                                 #   --task ID links that board task to the derived report
  rh agent list|info|write|status   # role files (.rh/agents/<role>.md) and running agents
                                 #   write <role> --refresh-clauses: append only the new clauses
  rh agent send <name> "<line>"  # steer one agent pane (agents.send / backend template)
  rh checklist            # recompute .rh/CHECKLIST.md from disk (ticks kept)
  rh preflight            # reconcile board, STATUS.md and the artifacts (session start)
  rh verify [--strict]    # every claim's evidence line, and its numbers against the cited files
  rh data add|check|drop|ls   # every result linked to its script and datasheet, hashed
                                 #   add --reattest --reason: same bytes, changed script
  rh learn topics|search|add|show|edit|retire|serve  # global knowledge DB (mistakes/learnings/instructions/maps)
                                 #   serve: the user's local web UI (add/edit/delete)
  rh taste [list]|add|edit|delete  # the user's coding taste, same DB; ask which apply, never assume
  rh side add|ls|show|set # side projects tracked beside the main board
  rh info <FILE.md>       # what that artifact is for, who owns it, its sections
  rh skill install [--dest DIR] [--force]
  rh describe   # AI-friendly map: phases, layout, env schema (decisions you must surface)

Global flags: --root DIR, --json (machine-readable).
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated

import typer
from rich.markdown import Markdown
from rich.prompt import Prompt

from . import __version__, config, paths, ui, workflow
from . import notify as notify_mod
from . import add as add_mod
from . import agents as agents_mod
from . import agentstate as agentstate_mod
from . import artifacts as artifacts_mod
from . import checklist as checklist_mod
from . import data as data_mod
from . import knowledge as knowledge_mod
from . import doctor as doctor_mod
from . import preflight as preflight_mod
from . import verify as verify_mod
from . import resume as resume_mod
from . import search as search_mod
from . import sides as sides_mod
from . import spawn as spawn_mod
from . import tasks as tasks_mod


def with_root(fn):
    def wrapper(args):
        root = paths.resolve_root(getattr(args, "root", None))
        return fn(args, root)

    wrapper.__name__ = fn.__name__
    return wrapper


def _installed_skill_stale() -> bool:
    """True when the default installed skill exists and differs from this build."""
    from importlib import resources

    dest = Path.home() / ".agents" / "skills" / "research-helper" / "SKILL.md"
    try:
        src = resources.files("rh").joinpath("skills", "research-helper", "SKILL.md")
        return dest.is_file() and dest.read_bytes() != src.read_bytes()
    except (OSError, AttributeError):
        return False


@with_root
def cmd_init(args, root: Path):
    """`rh init` — create the .rh/ workspace. Never overwrites what it did not archive.

    Existing files are never clobbered silently: without --force rh refuses and
    names what exists. --force archives env.json + tasks.json to
    `.rh/.bak/<timestamp>/` before writing (a copy — it keeps the originals). --clean archives the whole `.rh/` tree there
    first, so event logs and notes survive it. --dry-run writes nothing.
    """
    dry = bool(getattr(args, "dry_run", False))
    force = bool(getattr(args, "force", False))
    would_write: list[str] = []
    backups: list[str] = []

    # .rh/ layout is folders-only; ensure_layout never writes file contents
    d = paths.rh_dir(root)
    would_write += [
        f"create {d}/ (folders: logs/ notes/ tasks/ tmp/)",
        "create src/ results/ papers/ at root",
        "create .rh/env.json (config), .rh/agents/*.md (role files), .rh/CHECKLIST.md",
        "create .rh/HANDOFF.md (empty — the next session's to-do is written at session end)",
    ]

    # Sensitive existing files
    env_file = paths.env_json(root)
    tasks_file = paths.tasks_json(root)
    legacy_env = paths.env_md(root)
    had_env = env_file.exists()
    for f, what in ((env_file, "config"), (tasks_file, "task board")):
        if f.exists():
            would_write.append(
                f"{f} exists ({what}) — kept unless --force archives it first"
            )
    if legacy_env.exists():
        would_write.append(
            f"migrate legacy {legacy_env} → {env_file} + .rh/ENVIRONMENT.md "
            "(the markdown is archived, not deleted)"
        )
    if args.clean and d.exists():
        would_write.append(
            f"--clean: archive {d}/ to .rh/.bak/<timestamp>/ (event logs, notes included), then recreate it"
        )
    plan_file = paths.artifact_read_path(root, "PLAN.md")
    if plan_file.exists():
        would_write.append(
            f"PLAN.md already exists at {plan_file} — adopt it, do not overwrite"
        )

    # Existing role files
    role_files = sorted((d / "agents").glob("*.md")) if (d / "agents").is_dir() else []

    # The project name is the directory — no naming flag, no extra argument.
    # Change it later with `rh env set project.name=...`; the questionnaire may override.
    default_name = root.name

    # Non-destructive guard: existing files block without --force
    blocking = [str(f) for f in (env_file, tasks_file) if f.exists()]
    if blocking and not force and not args.clean:
        print(
            ui.colorize(
                "✗ refusing to overwrite existing files without --force:", ui.RED
            ),
            file=sys.stderr,
        )
        for b in blocking:
            print(f"  - {b}", file=sys.stderr)
        print(
            ui.colorize(
                "  --force archives a copy to .rh/.bak/<timestamp>/ and keeps the rest; "
                "--clean archives the whole .rh/ and recreates it",
                ui.DIM,
            ),
            file=sys.stderr,
        )
        return 1

    # Questionnaire answers (skippable — the Orchestrator asks later if skipped).
    # Defaults are the values already in env.json, so Enter never downgrades a
    # configured project.
    answers: dict[str, str] = {}
    skipped: list[str] = []
    if not args.non_interactive and not dry and not getattr(args, "json", False):
        answers, skipped = _init_questionnaire(args, root)

    # Effective name: questionnaire answer, else whatever env.json already has,
    # else the directory name
    name = answers.get("project.name") or ""

    if dry:
        if getattr(args, "json", False):
            ui.json_out(
                {
                    "root": str(root),
                    "would_write": would_write,
                    "dry_run": True,
                    "name": name,
                    "answers": answers,
                    "skipped": skipped,
                }
            )
            return 0
        print(ui.banner("rh init (dry-run)", f"{root}"))
        for w in would_write:
            print(f"  would {w}")
        if role_files:
            for rf in role_files:
                text = rf.read_text(encoding="utf-8", errors="replace")
                stale = agents_mod.CONTRACT_MARK not in text
                print(
                    f"  would keep role file {rf}"
                    + (
                        "  (older contract — `rh agent write "
                        f"{rf.stem} --refresh-clauses` appends only the new clauses)"
                        if stale
                        else ""
                    )
                )
        existing_name = ""
        if env_file.exists():
            try:
                block = json.loads(env_file.read_text(encoding="utf-8"))
                project = (
                    (block.get("project") or {}) if isinstance(block, dict) else {}
                )
                existing_name = str(project.get("name") or "")
            except (OSError, json.JSONDecodeError):
                existing_name = ""
        print(f"  would set project.name={name or existing_name or default_name}")
        if answers:
            print(f"  questionnaire answers: {answers}")
        if skipped:
            print(f"  would leave untouched: {', '.join(skipped)}")
        print(ui.colorize("  nothing written (dry-run)", ui.DIM))
        return 0

    # Archive before anything is overwritten or removed.
    if args.clean and d.exists():
        archived = paths.archive_tree(root, d)  # copy, then remove: nothing is lost
        backups.append(str(archived))
        print(ui.colorize(f"  --clean: archived {d}/ → {archived}", ui.YELLOW))
    else:
        for f in (env_file, tasks_file):
            if f.exists():
                backups.append(str(paths.backup_file(root, f)))

    d = paths.ensure_layout(root)
    migrated = config.migrate_legacy_env_md(root)
    if migrated:
        backups.append(str(migrated))
        print(
            ui.colorize(
                f"  migrated {legacy_env} → .rh/env.json + .rh/ENVIRONMENT.md "
                f"(archived {migrated})",
                ui.YELLOW,
            )
        )
    tasks_mod.TaskStore(root).load()  # ensure tasks.json shape exists lazily

    # env.json: created when missing, updated with the name/questionnaire answers,
    # otherwise left as it is
    env = config.load_env(root)
    if name:
        env.setdefault("project", {})["name"] = name
    elif not (env.get("project") or {}).get("name"):
        env.setdefault("project", {})["name"] = default_name
    for key, val in answers.items():
        if key == "harness":  # applied separately, below
            continue
        try:
            spec = config.schema_for(key)
            if spec is None:
                raise KeyError(key)
            config.set_nested(env, key, config.coerce_value(val, spec[1]))
        except (KeyError, TypeError, IndexError, ValueError):
            print(
                ui.colorize(
                    f"  ⚠ could not write {key}={val!r} — set it later with "
                    f"`rh env set {key}=...`",
                    ui.YELLOW,
                )
            )
    if answers.get("harness") and not config.apply_harness(env, answers["harness"]):
        print(
            ui.colorize(
                f"  ⚠ unknown harness {answers['harness']!r} — set the launch command "
                f"later with `rh env set agents.commands.orchestrator=...`",
                ui.YELLOW,
            )
        )
    # A blank agents.spawn takes the chosen backend's pane template; a template
    # the user already wrote is kept, same rule as the harness commands above.
    config.apply_backend(env, str((env.get("agents") or {}).get("backend") or ""))
    # An upgrade may repair a shipped launch command the user never edited; a
    # hand-written one is not a legacy template and is kept.
    harness = str((env.get("agents") or {}).get("cli") or "").strip().lower()
    refreshed_commands = (
        config.refresh_harness(env, harness) if force and harness else []
    )
    config.save_env(root, env)

    # Default role files: every role gets a scaffold to tailor with the user.
    # --force also refreshes a generated file nobody edited (a tailored one stays).
    agents_written = agents_mod.write_all(root, refresh=force)

    if not (d / ".gitkeep").exists():
        (d / ".gitkeep").write_text("")
    # The Orchestrator's to-do list, checked against the state we just wrote.
    checklist_file, checklist_data = checklist_mod.write_checklist(root, env)
    # Empty at init: the handoff is written only when a session ends, never
    # generated from STATUS/PLAN (rule 14).
    handoff_file = d / "HANDOFF.md"
    if not handoff_file.exists():
        handoff_file.write_text("", encoding="utf-8")
    skill_stale = force and _installed_skill_stale()
    if getattr(args, "json", False):
        ui.json_out(
            {
                "root": str(root),
                "rh_dir": str(d),
                "initialized": True,
                "backups": backups,
                "name": name,
                "answers": answers,
                "skipped": skipped,
                "env_json": str(env_file),
                "agents_written": [str(p) for p in agents_written],
                "commands_refreshed": refreshed_commands,
                "skill_stale": skill_stale,
                "checklist": str(checklist_file),
                "handoff": str(handoff_file),
                "pending": checklist_data["pending"],
            }
        )
        return 0
    print(ui.banner("rh init", f"{root}"))
    print(f"  {ui.colorize('✓', ui.GREEN)} created {d}/")
    for sub in ("logs/", "notes/", "tasks/", "tmp/"):
        print(f"  {ui.colorize('✓', ui.GREEN)} .rh/{sub}")
    print(f"  {ui.colorize('✓', ui.GREEN)} src/ results/ papers/ at root")
    if not had_env or args.clean:
        print(
            f"  {ui.colorize('✓', ui.GREEN)} .rh/env.json (config — `rh env show`, `rh env set KEY=VALUE`)"
        )
    else:
        print(f"  {ui.colorize('✓', ui.GREEN)} .rh/env.json updated")
    if refreshed_commands:
        print(
            f"  {ui.colorize('↷', ui.YELLOW)} refreshed shipped launch commands: "
            f"{', '.join(refreshed_commands)}"
        )
    if skill_stale:
        print(
            f"  {ui.colorize('↷', ui.YELLOW)} the installed research-helper skill is "
            "older than this build — run `rh skill install --force` to update it"
        )
    if agents_written:
        print(
            f"  {ui.colorize('✓', ui.GREEN)} .rh/agents/*.md ({len(agents_written)} role files — edit with the user)"
        )
    else:
        print(f"  {ui.colorize('↷', ui.DIM)} kept existing role files in .rh/agents/")
        stale_roles = [
            r
            for r in agents_mod.STARTER_ROLES
            for text in (agents_mod.read_role(root, r) or "",)
            if text and agents_mod.CONTRACT_MARK not in text
        ]
        if stale_roles:
            print(
                ui.colorize(
                    f"  ↷ {', '.join(stale_roles)} predate rh {__version__} — "
                    "`rh agent write <role> --refresh-clauses` appends only the new clauses",
                    ui.YELLOW,
                )
            )
    print(
        f"  {ui.colorize('✓', ui.GREEN)} .rh/CHECKLIST.md ({checklist_data['pending']} pending "
        f"— the Orchestrator's to-do list, read from its system prompt)"
    )
    print(
        f"  {ui.colorize('✓', ui.GREEN)} .rh/HANDOFF.md (empty until a session hands work to the next)"
    )
    print(
        f"  {ui.colorize('·', ui.DIM)} .rh/ENVIRONMENT.md is written in phase 2, after the environment interview"
    )
    for b in backups:
        print(f"  {ui.colorize('↷', ui.DIM)} archived (copy) to {b}")
    if plan_file.exists():
        print(
            f"  {ui.colorize('↷', ui.YELLOW)} PLAN.md already exists at {plan_file} — read it (rh info PLAN.md); its steps become tasks with `rh add task`, never by overwrite"
        )
    if skipped:
        print(
            ui.colorize(
                f"  skipped (Orchestrator will ask): {', '.join(skipped)}", ui.DIM
            )
        )
    taste_db = knowledge_mod.KnowledgeStore()
    taste_count = len(taste_db.list_tastes()) if taste_db.path.exists() else 0
    if taste_count:
        print(
            ui.colorize(
                f"  · known taste: {taste_count} — `rh taste` shows them; the Orchestrator "
                "asks which apply here, never assumes",
                ui.DIM,
            )
        )
    print()
    print(
        f"Next: {ui.colorize('rh doctor', ui.CYAN)}  ·  {ui.colorize('rh resume', ui.CYAN)}"
    )
    return 0


def _path_options(
    candidates: list[str], current: str, other: bool = True
) -> list[tuple]:
    """(value, label) options for a binary question, marking what is installed."""
    options: list[tuple] = []
    seen: set[str] = set()
    for name in candidates:
        if name in seen:
            continue
        seen.add(name)
        options.append(
            (name, f"{name}  " + ("✓ on PATH" if shutil.which(name) else "— not found"))
        )
    if current and current not in seen:
        options.append((current, f"{current}  (current, not on PATH)"))
    if other:
        options.append((None, "other — type it"))
    return options


def _rich_ask(console, *, default: str, choices: list[str] | None = None) -> str:
    """`rich.prompt.Prompt` with a compact `›` prompt (no `: ` suffix)."""
    ask = Prompt(
        "  [bold cyan]›[/]",
        console=console,
        choices=choices,
        show_choices=False,
        show_default=False,
    )
    ask.prompt_suffix = " "
    return ask(default=default)


def _ask_question(console, wizard, question: dict) -> str:
    """One answer via rich.prompt; numeric options map to their value.

    `s`, `q` and `other` stay commands, not values. Free-text questions accept
    anything; option questions also accept the value typed out.
    """
    options = question.get("options")
    default = question["default"]
    if not options:
        return _rich_ask(console, default=default).strip()
    values = [value for value, _label in options if value]
    choices = (
        [str(i) for i in range(1, len(options) + 1)] + values + ["other", "s", "q"]
    )
    raw = _rich_ask(console, choices=choices, default=default).strip()
    low = raw.lower()
    if low in ("s", "q"):
        return low
    if low == "other":
        wizard.extra_line()
        return _rich_ask(console, default="").strip()
    if raw.isdigit() and 1 <= int(raw) <= len(options):
        value = options[int(raw) - 1][0]
        if value is None:
            wizard.extra_line()
            return _rich_ask(console, default="").strip()
        return value
    return raw


def _init_questionnaire(args, root: Path) -> tuple[dict[str, str], list[str]]:
    """Ask the few questions that let env.json be born with answers.

    A compact rich wizard: the keys are printed once, then one question frame
    is redrawn in place. Enter keeps the shown default, Tab submits the line and
    moves on, `s` skips the key (the Orchestrator asks later), `q` finishes with
    the answers so far, Ctrl-C skips the rest. Options are numbered and include
    what is actually installed (agent CLIs, shells, backends).
    Non-interactive callers never reach here (--non-interactive, --json,
    --dry-run skip it entirely).
    """
    if not sys.stdin.isatty():
        return {}, []
    env = config.load_env(root)
    agents = env.get("agents") or {}
    harnesses = config.harness_names()
    current_cli = str(agents.get("cli") or "").strip().lower()
    default_harness = current_cli if current_cli in harnesses else ""
    shell_name = (
        str(agents.get("shell") or "") or Path(os.environ.get("SHELL", "")).name
    )
    shell_candidates = [
        s
        for s in ("fish", "zsh", "bash", "sh", "nushell", "tcsh")
        if shutil.which(s) or s == shell_name
    ]

    questions: list[dict] = [
        {
            "key": "project.name",
            "title": "Project name",
            "help": "only a label — the directory is the workspace",
            "options": None,
            "default": str((env.get("project") or {}).get("name") or root.name),
        },
        {
            "key": "project.deliverable",
            "title": "What does phase 8 deliver?",
            "help": "the output kind — a talk is slides, not a manuscript; the format is set later",
            "options": [
                (
                    kind,
                    f"{kind}  ({config.DELIVERABLE_STEMS.get(kind, 'configured file')})",
                )
                for kind in config.DELIVERABLE_KINDS
            ],
            "default": str(
                (env.get("project") or {}).get("deliverable") or "manuscript"
            ),
        },
        {
            "key": "agents.count",
            "title": "How many parallel agents for planning and research?",
            "help": "how many agents may run at once",
            "default": str(agents.get("count") or 1),
            "options": [
                ("1", "1 — one agent wears all hats"),
                ("2", "2 — + researcher"),
                ("3", "3 — + critique"),
                ("4", "4 — + reviewer"),
            ],
        },
        {
            "key": "agents.backend",
            "title": "Backend for parallel agents?",
            "help": "how agents open in panes",
            "default": str(agents.get("backend") or "none"),
            "options": [
                (
                    name,
                    f"{name}  "
                    + ("✓ on PATH" if shutil.which(name) else "— not found"),
                )
                for name in ("tmux", "herdr", "tuios")
            ]
            + [("none", "none — no panes (serial)")],
        },
        {
            "key": "agents.cli",
            "title": "Agent CLI binary?",
            "help": "detected on PATH; other lets you type one",
            "default": current_cli,
            "options": _path_options(resume_mod.detect_agent_clis(), current_cli),
        },
        {
            "key": "agents.shell",
            "title": "Your shell?",
            "help": "blank keeps $SHELL",
            "default": str(agents.get("shell") or ""),
            "options": [("", f"keep $SHELL ({shell_name or 'sh'})")]
            + _path_options(shell_candidates, str(agents.get("shell") or "")),
        },
        {
            "key": "agents.split",
            "title": "Pane layout for rh spawn?",
            "help": "blank asks at the first spawn",
            "default": str(agents.get("split") or ""),
            "options": [
                ("", "ask at the first spawn"),
                ("vertical", "vertical split"),
                ("horizontal", "horizontal split"),
                ("window", "new window / workspace"),
            ],
        },
        {
            "key": "harness",
            "title": "Harness start template?",
            "help": "fills agents.cli + agents.commands.*; existing commands are kept",
            "default": default_harness,
            "options": [("", "skip — set the commands later")]
            + [
                (
                    name,
                    f"{name}  "
                    + (
                        "✓ on PATH"
                        if shutil.which(
                            str(
                                (config.load_harnesses().get(name) or {}).get(
                                    "cli", name
                                )
                            )
                        )
                        else "— not found"
                    ),
                )
                for name in harnesses
            ],
        },
        {
            "key": "literature.library",
            "title": "PDF library / arXiv downloads?",
            "help": "papr manages papers and writes the manuscript from the same TUI",
            "default": str((env.get("literature") or {}).get("library") or "none"),
            "options": [
                (
                    name,
                    f"{name}  "
                    + ("✓ on PATH" if shutil.which(name) else "— not found")
                    + f" · {what}",
                )
                for name, what in (
                    ("papr", "TUI: paper library, arXiv download, manuscript"),
                    ("zot", "Zotero CLI"),
                    ("lit", "liteparse: PDF text out"),
                )
            ]
            + [("none", "none — keep papers/ by hand"), (None, "other — type it")],
        },
    ]

    answers: dict[str, str] = {}
    skipped: list[str] = []
    stopped = False  # q or Ctrl-C: finish with what we have
    console = ui.init_console()
    wizard = ui.InitWizard(console)
    ui.enable_tab_to_advance()
    wizard.header()

    for step, question in enumerate(questions, 1):
        key = question["key"]
        if stopped:
            skipped.append(key)
            continue
        wizard.question(
            step=step,
            total=len(questions),
            title=question["title"],
            help_text=question["help"],
            options=question["options"],
            default=question["default"],
            answered=len(answers),
            skipped=len(skipped),
        )
        try:
            answer = _ask_question(console, wizard, question)
        except (EOFError, KeyboardInterrupt):
            print()
            stopped = True
            skipped.append(key)
            continue
        low = answer.lower()
        if low == "s":
            skipped.append(key)
        elif low == "q":
            stopped = True
            skipped.append(key)
        elif key == "harness":
            if low in harnesses:
                answers[key] = low
            elif not answer and question["default"]:
                answers[key] = question["default"]
            else:
                skipped.append(key)
        else:
            answers[key] = answer
    return answers, skipped


def _env_value(value) -> str:
    """One-line display for a config value (dicts become provider/model)."""
    if isinstance(value, dict):
        if not value:
            return "—"
        if set(value) <= {"provider", "model", "thinking"}:
            model = value.get("model") or ""
            if not model:
                return "—"
            text = (
                f"{value.get('provider')}/{model}"
                if value.get("provider")
                else str(model)
            )
            if value.get("thinking"):
                text += f" (thinking: {value['thinking']})"
            return text
        return json.dumps(value, sort_keys=True)

    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) or "—"
    return str(value) if value not in ("", None) else "—"


def _safe_nested(env: dict, key: str):
    """Config value by dotted key, or None when the stored shape is malformed."""
    try:
        return config.get_nested(env, key)
    except (KeyError, IndexError, ValueError):
        return None


def _input_state(state: str) -> str:
    """`confirmed` as a quiet tick, `assumed` as the warning it is."""
    if state == "assumed":
        return ui.colorize("⚠ assumed", ui.YELLOW)
    return ui.colorize("✓ confirmed", ui.GREEN) if state else "—"


@with_root
def cmd_env_show(args, root: Path):
    env = config.load_env(root)
    if getattr(args, "json", False):
        ui.json_out(env)
        return 0
    problems = config.validate(env)
    print(ui.banner("ENV — current environment"))
    rows = [
        [key, _env_value(_safe_nested(env, key))]
        for key, _kind, _choices, _help in config.ENV_SCHEMA
    ]
    print(ui.table(["key", "value"], rows))
    tools = (env.get("project") or {}).get("environment") or []
    tools = [t for t in tools if isinstance(t, dict) and str(t.get("name", "")).strip()]
    if tools:
        print()
        print(
            ui.colorize("Project environment (the software this project runs)", ui.DIM)
        )
        print(
            ui.table(
                ["software", "version", "state", "what it is for"],
                [
                    [
                        str(t.get("name", "")),
                        str(t.get("version") or "—"),
                        _input_state(str(t.get("state") or "confirmed")),
                        str(t.get("note") or ""),
                    ]
                    for t in tools
                ],
            )
        )
    inputs = (env.get("project") or {}).get("inputs") or []
    inputs = [
        i for i in inputs if isinstance(i, dict) and str(i.get("name", "")).strip()
    ]
    if inputs:
        assumed = config.assumed_inputs(env)
        print()
        print(
            ui.colorize(
                "Project inputs (values a result multiplies — confirmed or assumed)",
                ui.DIM,
            )
        )
        print(
            ui.table(
                ["input", "value", "state", "who / when", "note"],
                [
                    [
                        str(i.get("name", "")),
                        str(i.get("value") or "—"),
                        _input_state(str(i.get("state") or "")),
                        " · ".join(
                            x
                            for x in (str(i.get("who") or ""), str(i.get("when") or ""))
                            if x
                        )
                        or "—",
                        str(i.get("note") or ""),
                    ]
                    for i in inputs
                ],
            )
        )
        if assumed:
            print(
                ui.colorize(
                    f"⚠ {len(assumed)} of {len(inputs)} assumed — a claim may not rest on one "
                    "until it is confirmed (who, when) or waived under rule 16",
                    ui.YELLOW,
                )
            )
    if config.user_plans(env):
        print()
        print(
            ui.colorize(
                "planners: none — the user is the planner "
                "(phase 4 gate: user-authored PLAN.md + user approval)",
                ui.DIM,
            )
        )
    tail = config.environment_notes(root)
    if tail.strip():
        print()
        print(ui.colorize("Environment notes (.rh/ENVIRONMENT.md)", ui.DIM))
        print(tail)
    if problems:
        print()
        print(ui.colorize("⚠ config problems:", ui.YELLOW))
        for p in problems:
            print(f"  - {p}")
    else:
        print()
        print(ui.colorize("✓ config valid", ui.GREEN))
    return 0


@with_root
def cmd_env_list(args, root: Path):
    if getattr(args, "json", False):
        ui.json_out(
            [
                {
                    "key": key,
                    "kind": kind,
                    "choices": list(choices),
                    "help": help_text,
                }
                for key, kind, choices, help_text in config.ENV_SCHEMA
            ]
        )
        return 0
    rows = [
        [key, kind, " ".join(str(c) for c in choices) or "—", help_text]
        for key, kind, choices, help_text in config.ENV_SCHEMA
    ]
    print(ui.table(["key", "kind", "choices", "help"], rows))
    print()
    print(ui.colorize("Also settable (any role name):", ui.DIM))
    for _pattern, kind, label, help_text in config.ENV_PATTERNS:
        print(f"  {ui.colorize(label, ui.CYAN)} ({kind}) — {help_text}")
    print(
        f"\n{ui.colorize('Set:', ui.DIM)} rh env set agents.count=2 agents.backend=tmux ..."
    )
    return 0


@with_root
def cmd_env_set(args, root: Path):
    env = config.load_env(root)
    if not args.pairs:
        # interactive-ish: show what's settable
        print("Usage: rh env set KEY=VALUE [KEY=VALUE ...]")
        print("Keys:")
        for key, kind, choices, _ in config.ENV_SCHEMA:
            print(f"  {key} ({kind}{choices})")
        for _pattern, kind, label, help_text in config.ENV_PATTERNS:
            print(f"  {label} ({kind}) — {help_text}")
        return 2
    for pair in args.pairs:
        if "=" not in pair:
            print(f"⚠ skipping {pair!r}: missing '='", file=sys.stderr)
            continue
        key, raw = pair.split("=", 1)
        key = key.strip()
        current = config.resolve_key(key)
        if current != key:
            print(ui.colorize(f"↷ {key} was renamed — writing {current}", ui.DIM))
            key = current
        spec = config.schema_for(key)
        if spec is None:
            print(f"⚠ unknown key {key!r} — see `rh env list`", file=sys.stderr)
            continue
        kind = spec[1]
        try:
            value = config.coerce_value(raw, kind, key)
        except ValueError as e:
            print(f"⚠ {key}: {e}", file=sys.stderr)
            continue
        try:
            config.set_nested(env, key, value)
        except (KeyError, IndexError, ValueError) as e:
            print(f"⚠ {key}: {e}", file=sys.stderr)
            continue
    problems = config.validate(env)
    if problems:
        # --json keeps stdout to one document: the warning is prose, so it goes to stderr
        out = sys.stderr if getattr(args, "json", False) else sys.stdout
        print(ui.colorize("Config problems (will still write):", ui.YELLOW), file=out)
        for p in problems:
            print(f"  - {p}", file=out)
        print(file=out)
    config.save_env(root, env)
    if getattr(args, "json", False):
        ui.json_out(env)
        return 0
    print(ui.colorize(f"✓ wrote {paths.env_json(root)}", ui.GREEN))
    print(json.dumps(env, indent=2))
    return 0


@with_root
def cmd_add(args, root: Path):
    paths.ensure_layout(root)
    body = args.message or "TODO: fill in"
    if args.target == "note":
        target, result = add_mod.add_note(root, args.heading, body, file=args.file)
    elif args.target == "log":
        if not args.role or not args.title:
            print("rh add log requires --role and --title", file=sys.stderr)
            return 2
        target = add_mod.add_log(root, args.role, args.title, body)
        result = "created"
    elif args.target == "task":
        store = tasks_mod.TaskStore(root)
        phase = args.phase if args.phase is not None else store.current_phase()
        deps = [d.strip() for d in (args.depends_on or "").split(",") if d.strip()]
        side = ""
        if getattr(args, "side", None):
            found = sides_mod.SideStore(root).find(args.side)
            if found is None:
                print(
                    ui.colorize(
                        f"✗ no side project {args.side!r} — `rh side add {args.side}` first",
                        ui.RED,
                    ),
                    file=sys.stderr,
                )
                return 1
            side = found["key"]
        try:
            task = store.add(
                args.heading,
                task_id=args.id,
                phase=phase,
                owner=args.owner,
                state=args.state,
                deliverable=args.deliverable,
                verify=args.verify,
                depends_on=deps,
                kind=args.kind,
                subtasks=args.subtask,
                side=side,
            )
        except ValueError as exc:  # duplicate id, bad state
            print(ui.colorize(f"✗ {exc}", ui.RED), file=sys.stderr)
            return 1
        if getattr(args, "json", False):
            ui.json_out(task)
            return 0
        print(
            ui.colorize(
                f"✓ task {task['id']} ({task['state']}, {tasks_mod.phase_name(phase)}"
                + (f", side {side}" if side else "")
                + ")",
                ui.GREEN,
            )
        )
        return 0
    else:
        # PLAN.md guard: warn when appending to a pre-existing plan
        if args.target == "plan":
            pf = paths.artifact_read_path(root, "PLAN.md")
            if pf.exists() and pf.stat().st_size > 0:
                print(
                    ui.colorize(
                        f"↷ PLAN.md already exists at {pf} — appended a step; read it first (rh info PLAN.md), then create the matching task with `rh add task --id <id>`",
                        ui.YELLOW,
                    )
                )
        target, result = add_mod.add_text(root, args.target, args.heading, body)
    if getattr(args, "json", False):
        ui.json_out({"target": str(target), "result": result})
        return 0
    print(ui.colorize(f"✓ {result} {target}", ui.GREEN))
    return 0


@with_root
def cmd_search(args, root: Path):
    hits, engine = search_mod.search(root, args.query, max_hits=args.max)
    if getattr(args, "json", False):
        ui.json_out(
            [
                {
                    "path": str(h.path.relative_to(root))
                    if h.path.is_relative_to(root)
                    else str(h.path),
                    "line": h.line_no,
                    "text": h.line.strip(),
                    "context": list(h.context),
                }
                for h in hits
            ]
        )
        return 0
    print(
        ui.banner(
            f"Search: {args.query}",
            f"engine: {engine} · {len(hits)} hits · root: {root}",
        )
    )
    if not hits:
        print(
            ui.colorize(
                "No matches. Try `rh search <different term>` or check .rh/ exists.",
                ui.YELLOW,
            )
        )
    for h in hits:
        print(h.render(root))
        print()
    return 0


def _learn_line(e: dict) -> str:
    head = e.get("problem") if e.get("kind") == "map" else e.get("title", "")
    line = f"{e.get('kind')}#{e.get('id')}  [{e.get('topic')}]  {head}"
    if e.get("kind") == "map" and e.get("approach"):
        line += f"  (approach: {e['approach']})"
    if e.get("state") != "active":
        line += f"  ({e.get('state')}: {e.get('retire_reason') or ''})"
    if e.get("kind") == "map" and e.get("open"):
        line += "  (open — no steps yet)"
    return line


def _learn_block(e: dict) -> None:
    print(_learn_line(e))
    if e.get("kind") == "map":
        for i, step in enumerate(e.get("steps") or [], 1):
            print(f"  {i}. {step}")
        for v in e.get("variations") or []:
            print(f"  if {v.get('when')} → {v.get('then')}")
    else:
        if e.get("detail"):
            print(f"  {e['detail']}")
        if e.get("fix"):
            print(f"  fix: {e['fix']}")
    meta = [
        f"tags: {', '.join(e.get('tags') or [])}" if e.get("tags") else "",
        f"from: {e['origin']}" if e.get("origin") else "",
        f"recorded {e.get('created_at', '')}",
    ]
    print(ui.colorize("  " + " · ".join(m for m in meta if m), ui.DIM))


@with_root
def cmd_learn(args, root: Path):
    """`rh learn …` — the global (cross-project) knowledge DB: mistakes, learnings,

    instructions and per-approach solution maps, scoped by --topic. Record a real
    mistake (and its fix), a reusable learning, or a helpful user instruction when
    it happens — terse, one line each; skip trivial editing slips. Search the topic
    before starting related work. There is no delete: `edit` corrects an entry,
    `retire --reason` supersedes one. `serve` opens the user's local web UI
    (add/edit/delete) for the same DB.
    """
    store = knowledge_mod.KnowledgeStore()
    action = (getattr(args, "action", None) or "topics").lower()
    as_json = getattr(args, "json", False)
    kind = (getattr(args, "kind", None) or "").lower()
    target = getattr(args, "target", None) or ""

    def notes(result: dict) -> None:
        out = sys.stderr if as_json else sys.stdout
        for w in result.get("warnings") or []:
            print(ui.colorize(f"⚠ {w}", ui.YELLOW), file=out)
        dup = result.get("duplicate")
        if dup:
            print(
                ui.colorize(
                    f"⚠ {dup['kind']}#{dup['id']} already records this in "
                    f"[{dup['title']}] — kept both; retire the stale one if this replaces it",
                    ui.YELLOW,
                ),
                file=out,
            )

    def emit(entry: dict, verb: str) -> int:
        if as_json:
            ui.json_out(entry)
        else:
            print(ui.colorize(f"✓ {verb} {_learn_line(entry)}", ui.GREEN))
        return 0

    try:
        if action == "serve":
            from . import kweb

            port = getattr(args, "port", None)
            kweb.serve(
                store,
                host=getattr(args, "host", "") or "127.0.0.1",
                port=8765 if port is None else int(port),
                open_browser=not getattr(args, "no_browser", False),
            )
            return 0
        if action == "topics":
            rows = store.topics()
            if as_json:
                ui.json_out(rows)
                return 0
            print(ui.banner("Knowledge topics", f"db: {store.path}"))
            if not rows:
                print(
                    ui.colorize(
                        "No topics yet — `rh learn add mistake --topic <slug> ...`",
                        ui.DIM,
                    )
                )
                return 0
            print(
                ui.table(
                    ["topic", "mistakes", "learnings", "instructions", "map", "open"],
                    [
                        [
                            r["topic"],
                            r["mistakes"],
                            r["learnings"],
                            r["instructions"],
                            r["map"],
                            r["open_map"],
                        ]
                        for r in rows
                    ],
                )
            )
            return 0
        if action == "search":
            # `rh learn search dark frame`: the words land in the kind/target slots.
            kind_filter = getattr(args, "kind_filter", "") or ""
            if kind in knowledge_mod.KINDS and target:
                query, kind_filter = target, kind_filter or kind
            else:
                query = " ".join(x for x in (kind, target) if x)
            if not query:
                print("✗ rh learn search needs a query", file=sys.stderr)
                return 2
            rows = store.search(
                query, topic=getattr(args, "topic", "") or "", kind=kind_filter
            )
            if as_json:
                ui.json_out(rows)
                return 0
            print(
                ui.banner(
                    f"Knowledge: {query}", f"{len(rows)} hit(s) · db: {store.path}"
                )
            )
            for e in rows:
                _learn_block(e)
                print()
            return 0
        if action in ("mistakes", "learnings", "instructions", "map") and kind not in (
            "step",
            "vary",
        ):
            rows = store.list_entries(
                action[:-1] if action != "map" else "map",
                topic=getattr(args, "topic", "") or "",
                include_retired=bool(getattr(args, "retired", False)),
                open_only=bool(getattr(args, "open_only", False)),
            )
            if as_json:
                ui.json_out(rows)
                return 0
            label = {
                "mistakes": "Mistakes",
                "learnings": "Learnings",
                "instructions": "Instructions",
                "map": "Solution maps",
            }[action]
            print(ui.banner(label, f"db: {store.path}"))
            if not rows:
                print(ui.colorize("Nothing recorded — see `rh learn add ...`", ui.DIM))
                return 0
            for e in rows:
                _learn_block(e)
                print()
            return 0
        if action == "map" and kind in ("step", "vary"):
            if not target.isdigit():
                print(f"✗ rh learn map {kind} needs a map id", file=sys.stderr)
                return 2
            if kind == "step":
                steps = getattr(args, "step", None) or []
                if not steps:
                    print("✗ rh learn map step needs --step", file=sys.stderr)
                    return 2
                entry = store.get("map", int(target))
                for s in steps:
                    entry = store.add_step(int(target), s)
            else:
                whens, thens = (
                    getattr(args, "when", None) or [],
                    getattr(args, "then", None) or [],
                )
                if len(whens) != len(thens) or not whens:
                    print(
                        "✗ rh learn map vary needs paired --when/--then",
                        file=sys.stderr,
                    )
                    return 2
                entry = store.get("map", int(target))
                for w, t in zip(whens, thens):
                    entry = store.add_variation(int(target), w, t)
            return emit(entry, "updated map")
        if action == "add":
            if kind == "map":
                whens, thens = (
                    getattr(args, "when", None) or [],
                    getattr(args, "then", None) or [],
                )
                if len(whens) != len(thens):
                    print("✗ --when/--then must come in pairs", file=sys.stderr)
                    return 2
                result = store.add_map(
                    getattr(args, "topic", "") or "",
                    getattr(args, "problem", "") or "",
                    approach=getattr(args, "approach", "") or "",
                    steps=getattr(args, "step", None) or [],
                    variations=[{"when": w, "then": t} for w, t in zip(whens, thens)],
                    tags=getattr(args, "tag", None) or [],
                    origin=getattr(args, "origin", "") or "",
                )
                notes(result)
                return emit(result["entry"], "recorded")
            if kind not in knowledge_mod.ENTRY_KINDS:
                print(
                    "✗ rh learn add needs mistake|learning|instruction|map",
                    file=sys.stderr,
                )
                return 2
            if not target:
                print("✗ rh learn add needs a one-line title", file=sys.stderr)
                return 2
            link_id = (
                getattr(args, "learning", None)
                if kind == "mistake"
                else getattr(args, "mistake", None)
            )
            result = store.add_entry(
                kind,
                getattr(args, "topic", "") or "",
                target,
                getattr(args, "message", "") or "",
                fix=getattr(args, "fix", "") or "" if kind == "mistake" else "",
                tags=getattr(args, "tag", None) or [],
                origin=getattr(args, "origin", "") or "",
                link_id=link_id,
            )
            notes(result)
            return emit(result["entry"], "recorded")
        if action == "show":
            if kind not in knowledge_mod.KINDS or not target.isdigit():
                print(
                    "✗ rh learn show <mistake|learning|instruction|map> <id>",
                    file=sys.stderr,
                )
                return 2
            shown = store.show(kind, int(target))
            if as_json:
                ui.json_out(shown)
                return 0
            _learn_block(shown["entry"])
            for label, linked in shown["links"].items():
                for e in linked:
                    print(f"  ↳ {label}: {_learn_line(e)}")
            return 0
        if action == "edit":
            if kind not in knowledge_mod.KINDS or not target.isdigit():
                print(
                    "✗ rh learn edit <mistake|learning|instruction|map> <id> ...",
                    file=sys.stderr,
                )
                return 2
            fields: dict = {}
            if kind == "map":
                fields["problem"] = getattr(args, "problem", None) or None
                fields["approach"] = getattr(args, "approach", None) or None
            else:
                fields["title"] = (
                    target if False else (getattr(args, "new_title", None) or None)
                )
                fields["detail"] = getattr(args, "message", None) or None
                if kind == "mistake":
                    fields["fix"] = getattr(args, "fix", None) or None
            fields["topic"] = getattr(args, "topic", None) or None
            if getattr(args, "tag", None):
                fields["tags"] = list(args.tag)
            fields["origin"] = getattr(args, "origin", None) or None
            result = store.edit(kind, int(target), **fields)
            notes(result)
            return emit(result["entry"], "edited")
        if action == "retire":
            if kind not in knowledge_mod.KINDS or not target.isdigit():
                print(
                    "✗ rh learn retire <mistake|learning|instruction|map> <id> --reason ...",
                    file=sys.stderr,
                )
                return 2
            entry = store.retire(
                kind,
                int(target),
                getattr(args, "reason", "") or "",
                superseded_by=getattr(args, "superseded_by", "") or "",
            )
            return emit(entry, "retired")
        print(
            ui.colorize(
                "✗ rh learn {topics|search|add|mistakes|learnings|instructions|map|show|edit|retire}",
                ui.RED,
            ),
            file=sys.stderr,
        )
        return 2
    except KeyError as exc:
        print(
            ui.colorize(f"✗ {exc.args[0] if exc.args else exc}", ui.RED),
            file=sys.stderr,
        )
        return 1
    except ValueError as exc:
        print(ui.colorize(f"✗ {exc}", ui.RED), file=sys.stderr)
        return 1


def _taste_line(e: dict) -> str:
    return f"taste#{e['id']}  [{e['topic']}]  {e['rule']}"


def _taste_block(e: dict) -> None:
    print(_taste_line(e))
    if e.get("why"):
        print(f"  why: {e['why']}")
    meta = [
        f"tags: {', '.join(e.get('tags') or [])}" if e.get("tags") else "",
        f"from: {e['origin']}" if e.get("origin") else "",
        f"recorded {e.get('created_at', '')}",
    ]
    print(ui.colorize("  " + " · ".join(m for m in meta if m), ui.DIM))


@with_root
def cmd_taste(args, root: Path):
    """`rh taste …` — the user's coding taste, kept in the global knowledge DB.

    One rule per row, scoped by --topic. A taste is knowledge, not an order: at
    the start of work the Orchestrator shows the matching rows and asks the user
    which ones apply to this project, then writes new ones here only when the
    user states or confirms them.
    """
    store = knowledge_mod.KnowledgeStore()
    action = (getattr(args, "action", None) or "list").lower()
    as_json = getattr(args, "json", False)
    target = getattr(args, "target", None) or ""

    def emit(entry: dict, verb: str) -> int:
        if as_json:
            ui.json_out(entry)
        else:
            print(ui.colorize(f"✓ {verb} {_taste_line(entry)}", ui.GREEN))
        return 0

    try:
        if action == "list":
            rows = store.list_tastes(topic=getattr(args, "topic", "") or "")
            if as_json:
                ui.json_out(rows)
                return 0
            print(ui.banner("Taste", f"{len(rows)} recorded · db: {store.path}"))
            if not rows:
                print(
                    ui.colorize(
                        'Nothing recorded — `rh taste add "<rule>" --topic <slug>`',
                        ui.DIM,
                    )
                )
                return 0
            for e in rows:
                _taste_block(e)
                print()
            print(
                ui.colorize(
                    "Ask the user which of these apply here before using them — a taste is not an instruction.",
                    ui.DIM,
                )
            )
            return 0
        if action == "add":
            if not target:
                print(
                    '✗ rh taste add needs its one-line rule, e.g. "Prefer pathlib over os.path"',
                    file=sys.stderr,
                )
                return 2
            result = store.add_taste(
                getattr(args, "topic", "") or "",
                target,
                why=getattr(args, "why", "") or "",
                tags=getattr(args, "tag", None) or [],
                origin=getattr(args, "origin", "") or "",
            )
            for w in result.get("warnings") or []:
                print(
                    ui.colorize(f"⚠ {w}", ui.YELLOW),
                    file=sys.stderr if as_json else sys.stdout,
                )
            dup = result.get("duplicate")
            if dup:
                print(
                    ui.colorize(
                        f"⚠ taste#{dup['id']} already records this in [{dup['rule']}] — kept both; delete the stale one if this replaces it",
                        ui.YELLOW,
                    ),
                    file=sys.stderr if as_json else sys.stdout,
                )
            return emit(result["entry"], "recorded")
        if action == "edit":
            if not target.isdigit():
                print(
                    "✗ rh taste edit <id> [--rule|--why|--topic|--tag|--from]",
                    file=sys.stderr,
                )
                return 2
            fields = {
                "rule": getattr(args, "rule", None) or None,
                "why": getattr(args, "why", None) or None,
                "topic": getattr(args, "topic", None) or None,
                "origin": getattr(args, "origin", None) or None,
            }
            if getattr(args, "tag", None):
                fields["tags"] = list(args.tag)
            result = store.edit_taste(int(target), **fields)
            for w in result.get("warnings") or []:
                print(
                    ui.colorize(f"⚠ {w}", ui.YELLOW),
                    file=sys.stderr if as_json else sys.stdout,
                )
            return emit(result["entry"], "edited")
        if action == "delete":
            if not target.isdigit():
                print("✗ rh taste delete <id> — `rh taste` lists ids", file=sys.stderr)
                return 2
            return emit(store.delete_taste(int(target)), "forgot")
        print(ui.colorize("✗ rh taste {list|add|edit|delete}", ui.RED), file=sys.stderr)
        return 2
    except KeyError as exc:
        print(
            ui.colorize(f"✗ {exc.args[0] if exc.args else exc}", ui.RED),
            file=sys.stderr,
        )
        return 1
    except ValueError as exc:
        print(ui.colorize(f"✗ {exc}", ui.RED), file=sys.stderr)
        return 1


@with_root
def cmd_task_set(args, root: Path):
    store = tasks_mod.TaskStore(root)
    fields = {
        k: v for k, v in (getattr(args, "fields", None) or {}).items() if v is not None
    }
    reason = str(getattr(args, "reason", "") or "")
    try:
        if fields and args.state:
            print(
                "✗ pass a state OR fields to change "
                "(--phase/--deliverable/--verify/--owner/--title), not both",
                file=sys.stderr,
            )
            return 2
        if not fields and not args.state:
            print(
                "✗ nothing to change: pass a STATE, or "
                "--phase/--deliverable/--verify/--owner/--title",
                file=sys.stderr,
            )
            return 2
        task = (
            store.set_fields(args.id, **fields)
            if fields
            else store.set_state(args.id, args.state)
        )
    except (KeyError, ValueError) as e:
        print(ui.colorize(f"✗ {e}", ui.RED), file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        ui.json_out({**task, "reason": reason})
        return 0
    if fields:
        what = ", ".join(f"{k}={v!r}" for k, v in fields.items())
        print(f"✓ {task['id']} corrected: {what}")
        if not reason:
            print(
                ui.colorize(
                    "  no --reason given — record why the old value was wrong in STATUS.md "
                    "history (the board keeps only the new value)",
                    ui.DIM,
                )
            )
    else:
        print(
            f"{ui.state_label(args.state)} {task['id']} — {task.get('title', args.id)}"
        )
    return 0


def _warn_corrupt(store: tasks_mod.TaskStore) -> None:
    """An empty table from an unreadable board must not look like an empty board."""
    if store.corrupt:
        print(
            ui.colorize(
                f"⚠ {store.file} is unreadable — the board shown is empty; "
                "fix the file or restore a copy from .rh/.bak/",
                ui.YELLOW,
            ),
            file=sys.stderr,
        )


@with_root
def cmd_task_info(args, root: Path):
    store = tasks_mod.TaskStore(root)
    task = store.get(args.id)
    _warn_corrupt(store)
    if task is None:
        print(
            ui.colorize(f"✗ no task {args.id} — `rh tasks` lists the board", ui.RED),
            file=sys.stderr,
        )
        return 1
    if getattr(args, "json", False):
        ui.json_out(task)
        return 0
    print(f"{ui.colorize(task['id'], ui.BOLD)}  {task['title']}")
    if task.get("subtask"):
        print(f"  subtask of {task['parent']} · {ui.state_label(task['state'])}")
        return 0
    print(
        f"  {tasks_mod.phase_name(task['phase'])} · owner {task.get('owner') or '—'} · "
        f"{ui.state_label(tasks_mod.task_state(task))}"
    )
    if tasks_mod.task_state(task) != task["state"]:
        n = len(tasks_mod.unresolved_subtasks(task))
        print(
            ui.colorize(
                f"  ⚠ marked {task['state']} but {n} subtask(s) are unfinished — "
                "the board counts it as unfinished",
                ui.YELLOW,
            )
        )
    for key in ("side", "deliverable", "verify", "risk", "kind", "timebox"):
        if task.get(key):
            print(f"  {key.replace('_', ' ')}: {task[key]}")
    if task.get("depends_on"):
        print(f"  depends on: {', '.join(task['depends_on'])}")
    print(
        f"  created {task.get('created_at', '—')} · updated {task.get('updated_at', '—')}"
    )
    subtasks = task.get("subtasks") or []
    if not subtasks:
        print(ui.colorize("  no subtasks", ui.DIM))
        return 0
    print("  subtasks:")
    for st in subtasks:
        print(f"    {ui.state_label(st['state'])} {st['id']}  {st['title']}")
    return 0


@with_root
def cmd_task_remove(args, root: Path):
    store = tasks_mod.TaskStore(root)
    try:
        task = store.remove(args.id, force=getattr(args, "force", False))
    except (KeyError, ValueError) as e:
        print(ui.colorize(f"✗ {e}", ui.RED), file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        ui.json_out(task)
        return 0
    print(f"✓ removed {task['id']} — {task.get('title', '')}")
    return 0


@with_root
def cmd_task_reorder(args, root: Path):
    store = tasks_mod.TaskStore(root)
    try:
        task = store.reorder(args.id, before=args.before, after=args.after)
    except (KeyError, ValueError) as e:
        print(ui.colorize(f"✗ {e}", ui.RED), file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        ui.json_out(task)
        return 0
    where = f"before {args.before}" if args.before else f"after {args.after}"
    print(f"✓ {task['id']} moved {where}")
    return 0


@with_root
def cmd_data(args, root: Path):
    """`rh data add|check|drop|ls` — every result linked to its script and datasheet."""
    store = data_mod.DataStore(root)
    action = (getattr(args, "action", None) or "ls").lower()
    as_json = getattr(args, "json", False)
    if store.corrupt:
        print(
            ui.colorize(
                f"⚠ {store.file} is unreadable — the registry shown is empty; "
                "fix it or restore a copy from .rh/.bak/",
                ui.YELLOW,
            ),
            file=sys.stderr,
        )
    if action == "add":
        batch = getattr(args, "batch", None)
        result = getattr(args, "result", None)
        if batch:
            if result:
                print(
                    "✗ pass either a result path or --batch FILE, not both",
                    file=sys.stderr,
                )
                return 2
            manifest = Path(batch).expanduser()
            manifest = manifest if manifest.is_absolute() else root / manifest
            try:
                items = data_mod.load_batch_manifest(manifest)
            except ValueError as exc:
                print(ui.colorize(f"✗ {exc}", ui.RED), file=sys.stderr)
                return 1
            report = store.add_many(items)
            if as_json:
                ui.json_out(report)
                return 0 if report["ok"] else 1
            for entry in report["added"]:
                print(
                    ui.colorize(f"✓ registered {entry['result']}", ui.GREEN)
                    + f" · script {entry.get('script')}"
                )
            for entry in report["updated"]:
                print(
                    ui.colorize(f"✓ updated {entry['result']}", ui.GREEN)
                    + f" · script {entry.get('script')}"
                )
            for err in report["errors"]:
                print(
                    ui.colorize(
                        f"✗ row {err['index'] + 1} {err.get('result') or ''}: {err['error']}",
                        ui.RED,
                    ),
                    file=sys.stderr,
                )
            print(
                ui.colorize(
                    f"✓ batch: {len(report['added'])} added, {len(report['updated'])} updated, "
                    f"{len(report['errors'])} failed",
                    ui.GREEN if report["ok"] else ui.YELLOW,
                )
            )
            return 0 if report["ok"] else 1
        if not result:
            print(
                "✗ rh data add needs a result path or --batch FILE, e.g. "
                "rh data add results/S07.csv --script src/s07.py",
                file=sys.stderr,
            )
            return 2
        if not getattr(args, "script", None):
            print(
                "✗ rh data add needs --script (the file that produced it)",
                file=sys.stderr,
            )
            return 2
        try:
            entry = store.add(
                result,
                script=args.script,
                sources=getattr(args, "source", None),
                note=getattr(args, "note", None),
                task=getattr(args, "task", None),
                replaces=getattr(args, "replaces", "") or "",
                reason=getattr(args, "reason", "") or "",
                reattest=bool(getattr(args, "reattest", False)),
            )
        except ValueError as exc:
            print(ui.colorize(f"✗ {exc}", ui.RED), file=sys.stderr)
            return 1
        if as_json:
            ui.json_out(entry)
            return 0
        if getattr(args, "reattest", False):
            print(
                ui.colorize(f"✓ re-attested {entry['result']}", ui.GREEN)
                + " · the prior script/source hashes are kept in its provenance"
            )
            return 0
        print(
            ui.colorize(f"✓ registered {entry['result']}", ui.GREEN)
            + f" · script {entry.get('script')}"
            + (
                f" · datasheet {', '.join(entry.get('sources') or [])}"
                if entry.get("sources")
                else ""
            )
        )
        if getattr(args, "replaces", None):
            old_entry = next(
                (
                    e
                    for e in store.load()["entries"]
                    if e.get("result")
                    == data_mod._rel(root, data_mod._abs(root, args.replaces))
                    and e.get("state") == "superseded"
                ),
                None,
            )
            archive = ((old_entry or {}).get("superseded") or {}).get("archive", "")
            detail = (
                f"archived to {archive} and removed from results/"
                if archive
                else "file was already missing on disk; record retired"
            )
            print(ui.colorize(f"  superseded {args.replaces}: {detail}", ui.DIM))
        return 0
    if action == "drop":
        result = getattr(args, "result", None)
        if not result:
            print("✗ rh data drop needs a result path", file=sys.stderr)
            return 2
        try:
            entry = store.drop(result, reason=getattr(args, "reason", "") or "")
        except ValueError as exc:
            print(ui.colorize(f"✗ {exc}", ui.RED), file=sys.stderr)
            return 1
        if as_json:
            ui.json_out(entry)
            return 0
        archive = entry["superseded"].get("archive", "")
        where = (
            f"archived to {archive}"
            if archive
            else "file was already missing on disk; record retired"
        )
        print(
            ui.colorize(f"✓ retired {entry['result']}", ui.GREEN)
            + f" — {where}, reason kept in .rh/data.json"
        )
        return 0
    if action == "check":
        if as_json:
            report = store.check()
            rc = 0 if report["ok"] else (1 if report["problems"] else 2)
            ui.json_out(report)
            return rc
        print(ui.banner("Data provenance"))
        entries: list[dict] = []
        problems_count = 0
        unreg_count = 0
        shown_unreg = 0
        for kind, payload in store.iter_check():
            if kind == "entries":
                entries = payload
                if entries:
                    rows = [
                        [
                            e.get("result", ""),
                            e.get("state", "current"),
                            e.get("script", ""),
                            ", ".join(e.get("sources") or []) or "—",
                        ]
                        for e in entries
                    ]
                    print(ui.table(["result", "state", "script", "datasheet"], rows))
            elif kind == "problem":
                problems_count += 1
                print(ui.colorize(f"✗ {payload}", ui.RED))
            elif kind == "unregistered":
                unreg_count += 1
                if shown_unreg < 25:
                    shown_unreg += 1
                    print(
                        ui.colorize(
                            f"✗ {payload}: no provenance — "
                            f"`rh data add {payload} --script <file>`",
                            ui.YELLOW,
                        )
                    )
        warnings = data_mod.no_datasheet_warnings(entries)
        for warning in warnings:
            print(ui.colorize(f"⚠ {warning}", ui.YELLOW))
        if not entries and not unreg_count and not problems_count:
            print(
                ui.colorize(
                    "No results yet — `rh data add <result> --script <file>` when one exists.",
                    ui.DIM,
                )
            )
            return 0
        if unreg_count > shown_unreg:
            print(
                ui.colorize(
                    f"  … and {unreg_count - shown_unreg} more unregistered result(s) — "
                    "use `rh data check --json` to list all",
                    ui.DIM,
                )
            )
        print()
        if not problems_count and not unreg_count:
            if warnings:
                print(
                    ui.colorize(
                        f"✓ every result links its script; {len(warnings)} have no "
                        "--from datasheet (advisory)",
                        ui.GREEN,
                    )
                )
            else:
                print(
                    ui.colorize(
                        "✓ every result links its script and datasheet", ui.GREEN
                    )
                )
        elif problems_count:
            print(
                ui.colorize(
                    f"✗ {problems_count} broken link(s), "
                    f"{unreg_count} unregistered result(s) — exit 1 (blocking)",
                    ui.RED,
                )
            )
        else:
            print(
                ui.colorize(
                    f"⚠ 0 broken link(s), {unreg_count} unregistered "
                    "result(s) — advisory only, exit 2; register them or record a waiver",
                    ui.YELLOW,
                )
            )
        return (
            0
            if not problems_count and not unreg_count
            else (1 if problems_count else 2)
        )
    if action != "ls":
        print(
            ui.colorize("✗ rh data {add|check|drop|ls} — pick one", ui.RED),
            file=sys.stderr,
        )
        return 2
    entries = store.load()["entries"]
    if as_json:
        ui.json_out(entries)
        return 0
    print(ui.banner("Data"))
    if not entries:
        print(
            ui.colorize(
                "Nothing registered — `rh data add <result> --script <file> "
                "[--from <datasheet>]`.",
                ui.DIM,
            )
        )
        return 0
    rows = [
        [
            e.get("result", ""),
            e.get("state", "current"),
            e.get("script", ""),
            ", ".join(e.get("sources") or []) or "—",
            (e.get("note") or (e.get("superseded") or {}).get("reason") or "")[:40],
        ]
        for e in entries
    ]
    print(ui.table(["result", "state", "script", "datasheet", "note"], rows))
    return 0


@with_root
def cmd_side(args, root: Path):
    """`rh side add|ls|show|set` — side projects tracked outside the main board."""
    store = sides_mod.SideStore(root)
    board = tasks_mod.TaskStore(root)
    action = (getattr(args, "action", None) or "ls").lower()
    as_json = getattr(args, "json", False)
    if store.corrupt:
        print(
            ui.colorize(
                f"⚠ {store.file} is unreadable — the side list shown is empty; "
                "fix it or restore a copy from .rh/.bak/",
                ui.YELLOW,
            ),
            file=sys.stderr,
        )

    def progress(key: str) -> dict:
        items = board.list(side=key)
        return {
            "total": len(items),
            "complete": sum(1 for t in items if tasks_mod.task_state(t) == "complete"),
            "working": sum(1 for t in items if tasks_mod.task_state(t) == "working"),
        }

    def emit(side: dict) -> None:
        p = progress(side["key"])
        if as_json:
            ui.json_out({**side, "tasks": p})
            return
        print(
            ui.colorize(side["key"], ui.BOLD)
            + f"  {side['state']} · {p['complete']}/{p['total']} tasks"
            + (f" · {p['working']} working" if p["working"] else "")
        )
        if side.get("purpose"):
            print(f"  {side['purpose']}")
        if side.get("note"):
            print(ui.colorize(f"  {side['note']}", ui.DIM))

    if action == "add":
        name = getattr(args, "name", None)
        if not name:
            print(
                '✗ rh side add needs a name, e.g. rh side add "conference slides"',
                file=sys.stderr,
            )
            return 2
        try:
            side = store.add(
                name,
                purpose=getattr(args, "purpose", "") or "",
                note=getattr(args, "note", "") or "",
            )
        except ValueError as exc:
            print(ui.colorize(f"✗ {exc}", ui.RED), file=sys.stderr)
            return 1
        emit(side)
        return 0
    if action == "set":
        name, value = getattr(args, "name", None), getattr(args, "value", None)
        if not name or not value:
            print(
                "✗ rh side set <name> " + "|".join(sides_mod.SIDE_STATES),
                file=sys.stderr,
            )
            return 2
        try:
            side = store.set_state(name, value)
        except (KeyError, ValueError) as exc:
            print(ui.colorize(f"✗ {exc}", ui.RED), file=sys.stderr)
            return 1
        emit(side)
        return 0
    if action == "show":
        name = getattr(args, "name", None)
        if not name:
            print("✗ rh side show <name>", file=sys.stderr)
            return 2
        side = store.find(name)
        if side is None:
            print(
                ui.colorize(f"✗ no side project {name!r} — `rh side`", ui.RED),
                file=sys.stderr,
            )
            return 1
        if as_json:
            ui.json_out({**side, "tasks": board.list(side=side["key"])})
            return 0
        emit(side)
        items = board.list(side=side["key"])
        if not items:
            print(
                ui.colorize(
                    '  no tasks yet — `rh add task "..." --side ' + side["key"] + "`",
                    ui.DIM,
                )
            )
            return 0
        print()
        rows = []
        for t in items:
            rows.append([t["id"], ui.state_label(t["state"]), (t["title"] or "")[:48]])
            for st in t.get("subtasks") or []:
                rows.append(
                    [
                        f"  ↳ {st['id']}",
                        ui.state_label(st["state"]),
                        ui.colorize(f"  {st['title']}"[:50], ui.DIM),
                    ]
                )
        print(ui.table(["id", "state", "title"], rows))
        return 0
    if action != "ls":
        print(
            ui.colorize("✗ rh side {add|ls|show|set} — pick one", ui.RED),
            file=sys.stderr,
        )
        return 2
    sides = store.list()
    if as_json:
        ui.json_out([{**s, "tasks": progress(s["key"])} for s in sides])
        return 0
    print(
        ui.banner(
            "Side projects",
            "tracked beside the main board — they never move its progress",
        )
    )
    if not sides:
        print(
            ui.colorize(
                'None yet — `rh side add "conference slides" --purpose "10 min talk"`, '
                'then `rh add task "..." --side conference-slides`.',
                ui.DIM,
            )
        )
        return 0
    rows = []
    for s in sides:
        p = progress(s["key"])
        if s["state"] == "active" and p["total"] == 0:
            flag = "no tasks yet"
        elif s["state"] in ("done", "dropped") and p["working"]:
            flag = "⚠ open tasks"
        elif s["state"] == "paused" and p["working"]:
            flag = "⚠ working"
        else:
            flag = ""
        rows.append(
            [
                s["key"],
                s["state"],
                f"{p['complete']}/{p['total']}",
                (s.get("purpose") or "")[:40],
                flag,
            ]
        )
    print(ui.table(["side", "state", "tasks", "purpose", "flag"], rows))
    return 0


def group_tasks(tasks):
    """openspec-style grouping: Draft (no tasks) / Active / Complete."""
    draft = [
        t
        for t in tasks
        if tasks_mod.task_state(t) == "idle"
        and not any(s["state"] != "idle" for s in t.get("subtasks", []))
    ]
    active = [t for t in tasks if tasks_mod.task_state(t) == "working"]
    complete = [t for t in tasks if tasks_mod.task_state(t) == "complete"]
    cancelled = [t for t in tasks if tasks_mod.task_state(t) == "cancelled"]
    remaining = [
        t
        for t in tasks
        if t not in draft
        and t not in active
        and t not in complete
        and t not in cancelled
    ]
    return {
        "draft": draft,
        "active": active,
        "complete": complete,
        "cancelled": cancelled,
        "remaining": remaining,
    }


@with_root
def cmd_tasks(args, root: Path):
    store = tasks_mod.TaskStore(root)
    env = config.load_env(root)
    current = store.current_phase()
    side = getattr(args, "side", None) or None
    summary = store.summary(side=side) if side else store.summary()
    _warn_corrupt(store)
    # Cancelled work is decided, not pending: it stays out of the board unless
    # asked for, so the table only ever shows work that is still in play.
    shown_state = "cancelled" if getattr(args, "cancelled", False) else args.state
    tasks = store.list(phase=args.phase, state=shown_state, side=side)
    if shown_state != "cancelled":
        tasks = [t for t in tasks if t["state"] != "cancelled"]
    groups = group_tasks(tasks)
    # phase gate (SKILL.md §3): warnings when the pipeline is skipped
    gate = config.phase_gate(root, env)
    if getattr(args, "json", False):
        ui.json_out(
            {
                "summary": summary,
                "tasks": tasks,
                "groups": {k: [t["id"] for t in v] for k, v in groups.items()},
                "gate": gate,
            }
        )
        return 0
    print(ui.banner("Tasks" + (f" — side: {side}" if side else "")))
    print(ui.phase_rail(current, done=gate["done"]))
    print()
    # one bar for the board — subtask counts show inline on each task row
    print(
        f"{ui.bar(summary['pct'])}  {summary['complete']}/{summary['total']} tasks complete · "
        f"{summary['working']} working · {summary['idle']} idle"
    )
    if summary["subtasks_total"]:
        sc = summary["subtasks_complete"]
        st = summary["subtasks_total"]
        print(ui.colorize(f"Subtasks: {sc}/{st} complete", ui.DIM))
    print()
    if gate["problems"]:
        for p in gate["problems"]:
            print(ui.colorize(f"⚠ {p}", ui.YELLOW))
        print(
            ui.colorize(
                "  (SKILL.md §3 hard gates: resolve these or ask the user to waive.)",
                ui.DIM,
            )
        )
        print()
    if not tasks:
        # An empty view is not an empty board: cancelled work still needs the
        # pointer to `-c`, which is the only way back to it.
        if getattr(args, "cancelled", False):
            print(
                ui.colorize("No cancelled tasks — `rh tasks` shows the board.", ui.DIM)
            )
        elif summary["cancelled"] and not getattr(args, "cancelled", False):
            print(
                ui.colorize(
                    f"{summary['cancelled']} tasks cancelled — check with `rh tasks -c`",
                    ui.DIM,
                )
            )
        elif summary["cancelled"]:
            pass
        elif side:
            print(
                ui.colorize(
                    f'No tasks in {side} — `rh add task "..." --side {side}`.', ui.DIM
                )
            )
        else:
            print(
                ui.colorize(
                    'No tasks yet — `rh add task "..."` (repeatable `--subtask`).',
                    ui.DIM,
                )
            )
        return 0
    # one table — the state column replaces the old Draft/Active/Complete lanes,
    # and a task's subtasks sit indented directly under it
    rows = []
    for t in tasks:
        state = tasks_mod.task_state(t)
        flag = ""
        if state != t["state"]:
            n = len(tasks_mod.unresolved_subtasks(t))
            flag = f" ⚠ {n} subtask{'s' if n != 1 else ''} unfinished"
        rows.append(
            [
                t["id"],
                ui.state_label(state) + ui.colorize(flag, ui.YELLOW),
                tasks_mod.phase_name(t["phase"]),
                (t["title"] or "")[:42],
            ]
        )
        for st in t.get("subtasks") or []:
            rows.append(
                [
                    f"  ↳ {st['id']}",
                    ui.state_label(st["state"]),
                    "",
                    ui.colorize(f"  {st['title']}"[:44], ui.DIM),
                ]
            )
    print(ui.table(["id", "state", "phase", "title"], rows))
    if summary["cancelled"] and not getattr(args, "cancelled", False):
        print()
        print(
            ui.colorize(
                f"{summary['cancelled']} tasks cancelled — check with `rh tasks -c`",
                ui.DIM,
            )
        )
    if not side:
        all_tasks = store.list(include_sides=True)
        side_tasks = [t for t in all_tasks if t.get("side")]
        if side_tasks:
            names = sorted({str(t.get("side")) for t in side_tasks})
            print()
            print(
                ui.colorize(
                    f"{len(side_tasks)} side-project task(s) ({', '.join(names)}) — "
                    "`rh side`, or `rh tasks --side <name>`",
                    ui.DIM,
                )
            )
    return 0


def _side_progress(store: tasks_mod.TaskStore) -> list[dict]:
    """Side projects with their own task counts — never part of the main summary."""
    rows = []
    for side in sides_mod.SideStore(store.root).list():
        items = store.list(side=side["key"])
        rows.append(
            {
                **side,
                "tasks": {
                    "total": len(items),
                    "complete": sum(
                        1 for t in items if tasks_mod.task_state(t) == "complete"
                    ),
                    "working": sum(
                        1 for t in items if tasks_mod.task_state(t) == "working"
                    ),
                },
            }
        )
    return rows


@with_root
def cmd_status(args, root: Path):
    env = config.load_env(root)
    store = tasks_mod.TaskStore(root)
    summary = store.summary()
    _warn_corrupt(store)
    gate = config.phase_gate(root, env)
    if getattr(args, "json", False):
        ui.json_out(
            {
                "root": str(root),
                "name": env.get("project", {}).get("name", ""),
                "phase": summary["current_phase"],
                "phase_name": tasks_mod.phase_name(summary["current_phase"]),
                "summary": summary,
                "gate": gate,
                "sides": _side_progress(store),
                "initialized": (root / ".rh").exists(),
            }
        )
        return 0
    name = env.get("project", {}).get("name") or "untitled"
    print(ui.banner(f"{name} — status", str(root)))
    print(f"Project: {name} · Phase: {tasks_mod.phase_name(summary['current_phase'])}")
    print()
    if gate["problems"]:
        for p in gate["problems"]:
            print(ui.colorize(f"⚠ {p}", ui.YELLOW))
        print(
            ui.colorize(
                "  (SKILL.md §3 hard gates: resolve these or ask the user to waive.)",
                ui.DIM,
            )
        )
        print()
    print(ui.phase_rail(summary["current_phase"], done=gate["done"]))
    print()
    # ONE overall progress line — the phase rail above already shows position,
    # and the per-phase bars below show the breakdown, so no repeats here.
    print(
        f"{ui.bar(summary['pct'], width=24)}  {summary['complete']}/{summary['total']} tasks · "
        f"{summary['working']} working · {summary['idle']} idle"
        + (f" · {summary['cancelled']} cancelled" if summary["cancelled"] else "")
    )
    taste_db = knowledge_mod.KnowledgeStore()
    taste_count = len(taste_db.list_tastes()) if taste_db.path.exists() else 0
    if taste_count:
        print(
            ui.colorize(
                f"known taste: {taste_count} — `rh taste` lists them; ask the user which "
                "apply here before using them (a taste is not an instruction)",
                ui.DIM,
            )
        )
    sides = _side_progress(store)
    if sides:
        print(
            ui.colorize(
                "side projects: "
                + " · ".join(
                    f"{s['key']} {s['tasks']['complete']}/{s['tasks']['total']} {s['state']}"
                    for s in sides
                ),
                ui.DIM,
            )
        )
    print()
    # per-phase progress only — the task/subtask detail lives in `rh tasks`
    by_phase: dict[int, list[dict]] = {}
    for t in store.list():
        by_phase.setdefault(t["phase"], []).append(t)
    if not by_phase:
        print(
            ui.colorize(
                "No tasks — create them from PLAN.md with `rh add task` (see `rh info PLAN.md`).",
                ui.DIM,
            )
        )
    elif len(by_phase) == 1:
        # one phase means a per-phase bar would just repeat the line above
        only = next(iter(by_phase))
        working = [
            t["id"] for t in by_phase[only] if tasks_mod.task_state(t) == "working"
        ]
        now = f" · working: {', '.join(working)}" if working else ""
        print(
            ui.colorize(
                f"all {len(by_phase[only])} tasks are in "
                f"{tasks_mod.phase_name(only)}{now} · detail: `rh tasks`",
                ui.DIM,
            )
        )
    else:
        for phase in sorted(by_phase):
            phase_tasks = by_phase[phase]
            # cancelled counts as resolved here, same as the overall bar
            done = sum(
                1
                for t in phase_tasks
                if tasks_mod.task_state(t) in ("complete", "cancelled")
            )
            working = [
                t["id"] for t in phase_tasks if tasks_mod.task_state(t) == "working"
            ]
            bar_pct = round(100 * done / len(phase_tasks)) if phase_tasks else 0
            now = f" · working: {', '.join(working)}" if working else ""
            print(
                f"{ui.colorize(tasks_mod.phase_name(phase), ui.BOLD)}  "
                f"{ui.bar(bar_pct, width=14)}  ({done}/{len(phase_tasks)}){now}"
            )
        print(ui.colorize("  task + subtask detail: `rh tasks`", ui.DIM))
    return 0


@with_root
def cmd_workflow(args, root: Path):
    """View the PROJECT's workflow diagram — agent-authored, CLI-rendered.

    Prefers `.rh/workflow.drawio` (native and editable; `rh workflow` exports it to
    `.rh/workflow.png` with the draw.io CLI) and falls back to `.rh/workflow.mmd`.
    rh only ever *displays* the diagram: nothing is invented when neither exists.
    """
    store = tasks_mod.TaskStore(root)
    current = store.current_phase()
    gate = config.phase_gate(root)
    rh = paths.rh_dir(root)
    src_file, kind = workflow.source(root)
    fmt = "svg" if args.svg else "png"
    drawio_ready = workflow.drawio_bin() is not None
    mmd = rh / "workflow.mmd"

    def export(force: bool = False) -> tuple[Path | None, str]:
        """Export the drawio source, unless the image is newer than the source."""
        out = rh / f"workflow.{fmt}"
        fresh = (
            out.exists()
            and src_file is not None
            and out.stat().st_mtime >= src_file.stat().st_mtime
        )
        if fresh and not force:
            return out, "up to date"
        if src_file is None:
            return None, "no workflow source"
        return workflow.export_drawio(root, src_file, fmt=fmt, out_name="workflow")

    def show_mermaid(src: str) -> tuple[str | None, str | None]:
        art, tool = (None, None)
        if not args.no_render:
            art, tool = workflow.render_ascii(root, src)
        return art, tool

    # --json: machine contract — no UI chrome, only the object
    if getattr(args, "json", False):
        if args.tools:
            ui.json_out(
                {
                    "ascii_tools": workflow.ascii_tools(),
                    "diagram_tools": workflow.diagram_tools(),
                    "drawio": bool(drawio_ready),
                }
            )
            return 0
        data = {
            "has_workflow": src_file is not None,
            "workflow_file": str(src_file or rh / "workflow.drawio"),
            "source": kind,
            "drawio_tool": drawio_ready,
            "ascii_tools": workflow.ascii_tools(),
            "diagram_tools": workflow.diagram_tools(),
        }
        if src_file is None:
            ui.json_out(data)
            return 0
        data["current_phase"] = current
        data["gate"] = gate
        rendered = None
        render_message = ""
        if kind == "drawio":
            if args.no_render:
                render_message = "not exported (--no-render)"
            else:
                img, render_message = export(force=bool(args.png or args.svg))
                rendered = str(img) if img else None
            data.update(
                {
                    "rendered": rendered,
                    "render_message": render_message,
                    "ascii_ok": False,
                    "ascii_tool": None,
                }
            )
        else:
            art, tool = show_mermaid(src_file.read_text(encoding="utf-8"))
            if (args.png or args.svg) and workflow.diagram_tools():
                img, _ = workflow.render_image(
                    root,
                    src_file.read_text(encoding="utf-8"),
                    fmt=fmt,
                    out_name="workflow",
                )
                rendered = str(img) if img else None
            data.update(
                {"rendered": rendered, "ascii_ok": art is not None, "ascii_tool": tool}
            )
        ui.json_out(data)
        return 0

    # pure-output modes first: everything below adds UI chrome around them
    if args.tools:
        print(
            ui.banner(
                "Renderers",
                "rh workflow: external tools are optional — the built-in text view always works",
            )
        )
        rows = [
            [
                "drawio (draw.io png/svg)",
                "✓ installed" if drawio_ready else "—",
                " | ".join(workflow.DRAWIO_BINS)
                + " — exports .rh/workflow.drawio to .rh/workflow.png",
            ],
            ["built-in text", "always", "compact node/edge view from the .mmd"],
        ]
        for tool, spec in workflow.ASCII_TOOLS.items():
            rows.append(
                [
                    f"{tool} (ascii)",
                    "✓ installed" if workflow.tool_installed(tool) else "—",
                    f"{' | '.join(spec['bins'])} — {workflow.ASCII_TOOL_INSTALL.get(tool, '')}",
                ]
            )
        for tool, spec in workflow.DIAGRAM_TOOLS.items():
            rows.append(
                [
                    f"{tool} (svg/png)",
                    "✓ installed" if workflow.tool_installed(tool) else "—",
                    f"{' | '.join(spec['bins'])} — writes .rh/workflow.svg|png",
                ]
            )
        print(ui.table(["renderer", "state", "how"], rows))
        return 0
    print(ui.banner("Workflow"))
    print(ui.colorize("Phase pipeline (SKILL.md §3, constant):", ui.DIM))
    print(ui.phase_rail(current, done=gate["done"]))
    print()

    if src_file is None:
        print(ui.colorize("⏳ workflow diagram: still pending.", ui.YELLOW))
        print(
            ui.colorize(
                "  Author .rh/workflow.drawio with the drawio-design skill when `rh workflow --tools`",
                ui.DIM,
            )
        )
        print(
            ui.colorize(
                "  shows drawio, else .rh/workflow.mmd (follow its style guide and visual-type example,",
                ui.DIM,
            )
        )
        print(
            ui.colorize(
                "  run check_drawio.py, keep plain-language step labels, phase lanes, conditional",
                ui.DIM,
            )
        )
        print(
            ui.colorize(
                "  arrows, the current step and a legend). rh only displays it and",
                ui.DIM,
            )
        )
        print(
            ui.colorize(
                "  it and exports the PNG; it never creates or overwrites the source.",
                ui.DIM,
            )
        )
        return 0

    if kind == "drawio":
        print(f"{ui.colorize('Diagram', ui.BOLD)} .rh/workflow.drawio")
        if args.no_render:
            print(ui.colorize("  not exported (--no-render)", ui.DIM))
        elif not drawio_ready:
            print(
                ui.colorize(
                    "⚠ draw.io CLI not installed — install `drawio` to export the PNG; "
                    "the source is still the diagram",
                    ui.YELLOW,
                )
            )
        else:
            img, msg = export(force=bool(args.png or args.svg))
            if img:
                print(ui.colorize(f"  ✓ {msg}: {img}", ui.GREEN))
            else:
                print(ui.colorize(f"  ⚠ {msg}", ui.YELLOW))
        # The mermaid file is still read when it exists, so a project mid-migration
        # keeps its terminal view until the drawio source is complete.
        if mmd.is_file() and mmd.stat().st_size > 0:
            art, tool = show_mermaid(mmd.read_text(encoding="utf-8"))
            if art:
                print()
                print(
                    f"{ui.colorize('Also .rh/workflow.mmd', ui.BOLD)} "
                    f"{ui.colorize(f'(via {tool})', ui.DIM)}"
                )
                print(art)
        return 0

    src = src_file.read_text(encoding="utf-8")
    art, tool = show_mermaid(src)
    if art:
        print(
            f"{ui.colorize('Diagram', ui.BOLD)} {ui.colorize(f'(via {tool})', ui.DIM)}"
        )
        print(art)
        print()
    elif not args.no_render:
        installed = workflow.ascii_tools()
        if installed:
            print(
                ui.colorize(
                    f"⚠ ascii render failed via {installed[0]} — check the .mmd syntax",
                    ui.YELLOW,
                )
            )
        else:
            print(
                ui.colorize(
                    "No ASCII renderer installed — nothing downloaded without your say-so.",
                    ui.YELLOW,
                )
            )
            print(
                ui.colorize(
                    "  Options (install one, or run the npx form yourself — it fetches into the npm cache):",
                    ui.DIM,
                )
            )
            for line in workflow.ASCII_TOOL_INSTALL.values():
                print(f"  · {line}")
            for line in workflow.ASCII_NO_INSTALL.values():
                print(f"  · {line}")
    if (args.png or args.svg) and workflow.diagram_tools():
        img, msg = workflow.render_image(root, src, fmt=fmt, out_name="workflow")
        if img:
            print(ui.colorize(f"✓ {msg}: {img}", ui.GREEN))
        else:
            print(ui.colorize(f"⚠ {msg}", ui.YELLOW))
    return 0


# Hard prerequisites to ENTER a phase (SKILL.md §3 exit gates). Absent keys =
# no hard requirement (e.g. LITERATURE may be user-agreed skipped).
REQUIRED_BEFORE = {1: (0,), 2: (1,), 3: (2,), 5: (4,), 6: (0, 1, 2, 4)}


@with_root
def cmd_phase_set(args, root: Path):
    store = tasks_mod.TaskStore(root)
    current = store.current_phase()
    gate = config.phase_gate(root)
    plans = config.user_plans(config.load_env(root))

    def exit_gate(phase: int) -> str:
        return tasks_mod.phase_exit(phase, plans)

    if args.phase is None or args.phase == current:
        # `rh tasks phase` — the phase is a gate, not a badge: show what it costs to leave it
        if getattr(args, "json", False):
            ui.json_out(
                {
                    "phase": current,
                    "phase_name": tasks_mod.phase_name(current),
                    "exit_gate": exit_gate(current),
                    "met": gate["done"][current],
                    "gate": gate,
                }
            )
            return 0
        print(ui.banner(f"Phase {tasks_mod.phase_name(current)}"))
        status = (
            ui.colorize("met", ui.GREEN)
            if gate["done"][current]
            else ui.colorize("unmet", ui.YELLOW)
        )
        print(f"  exit gate ({status}): {exit_gate(current)}")
        for warning in config.data_warnings(root):
            print(ui.colorize(f"  ⚠ {warning}", ui.YELLOW))
        for warning in config.verify_warnings(root):
            print(ui.colorize(f"  ⚠ {warning}", ui.YELLOW))
        for warning in config.input_warnings(root):
            print(ui.colorize(f"  ⚠ {warning}", ui.YELLOW))
        if args.phase is None:
            nxt = min(current + 1, 9)
            if nxt != current:
                print(f"  next   → {tasks_mod.phase_name(nxt)}: {exit_gate(nxt)}")
            print(
                ui.colorize(
                    "  set it with `rh tasks phase N` (gated; --force records a waiver)",
                    ui.DIM,
                )
            )
        return 0

    if args.phase > current and not args.force:
        # hard gate (SKILL.md §3): do not enter the next phase with an unmet gate
        unmet = [i for i in REQUIRED_BEFORE.get(args.phase, ()) if not gate["done"][i]]
        # phase 9 CLOSE closes a document nobody checked: entering it needs a pass on
        # the current bytes, not one from before the last edit (rule 18)
        stale = config.verify_warnings(root) if args.phase >= 9 else []
        if unmet or stale:
            names = ", ".join(tasks_mod.phase_name(i) for i in unmet)
            reason = (
                f"unmet exit gates: {names}" if unmet else "the phase-8 gate is not met"
            )
            print(
                ui.colorize(
                    f"✗ refusing to enter {tasks_mod.phase_name(args.phase)} — {reason}",
                    ui.RED,
                ),
                file=sys.stderr,
            )
            for i in unmet:
                print(
                    f"  - {tasks_mod.phase_name(i)}: {exit_gate(i)}",
                    file=sys.stderr,
                )
            for warning in stale:
                print(f"  - {warning}", file=sys.stderr)
            print(
                ui.colorize(
                    "  or re-run with --force and record the waiver in STATUS.md (SKILL.md §0 rule 11)",
                    ui.DIM,
                ),
                file=sys.stderr,
            )
            return 1
    store.set_phase(args.phase)
    # soft warnings: gates that may be user-agreed skips
    soft = [
        i
        for i in range(args.phase)
        if i not in REQUIRED_BEFORE.get(args.phase, ())
        and not gate["done"][i]
        and i > current
    ]
    if soft and not args.force:
        names = ", ".join(tasks_mod.phase_name(i) for i in soft)
        print(
            ui.colorize(
                f"⚠ skipping ahead past {names} without artifacts — if user-agreed, note the waiver in STATUS.md (§0 rule 11)",
                ui.YELLOW,
            ),
            file=sys.stderr,
        )
    if getattr(args, "json", False):
        ui.json_out(
            {
                "phase": args.phase,
                "phase_name": tasks_mod.phase_name(args.phase),
                "exit_gate": exit_gate(args.phase),
                "forced": args.force,
                "gate": gate,
            }
        )
        return 0
    print(ui.colorize(f"✓ phase → {tasks_mod.phase_name(args.phase)}", ui.GREEN))
    print(f"  exit gate: {exit_gate(args.phase)}")
    return 0


@with_root
def cmd_describe(args, root: Path):
    from . import tasks as task_mod

    info = {
        "version": __version__,
        "root": str(root),
        "layout": {
            ".rh/env.json": "the config (phase 0) — read with `rh env show`, written with `rh env set` (§2)",
            ".rh/ENVIRONMENT.md": "Orchestrator-written environment notes (§3 phase 2)",
            ".rh/CHECKLIST.md": "generated orchestrator to-do list (written by rh init)",
            ".rh/PROBLEM.md": "purpose, goal, scope, success criteria, falsifier (§3 phase 1)",
            ".rh/PLAN.md": "approved steps (§4)",
            ".rh/STATUS.md": "state (§5) — artifacts outrank it (rule 9); `rh preflight` names the liar",
            ".rh/HANDOFF.md": "the next session's first move, authored at session end (rule 14)",
            ".rh/LITERATURE.md": "paper takes with DOI (§3)",
            ".rh/OUTPUT_LAYOUT.md": "output skeleton + comparable-paper patterns (§3)",
            ".rh/GAPS.md": "implementation sourcing, upstream gaps and credit (§3+)",
            ".rh/ISSUES.md": "open issues and defects met during the work",
            ".rh/MANUSCRIPT.md": "default deliverable source named by project.deliverable + project.manuscript (MANUSCRIPT.* / REPORT.* / SLIDES.md / NOTES.md / LETTER.*, or project.deliverable_file)",
            ".rh/agents/": "per-role role files (`<role>.md`) and per-agent state (`<name>.json`)",
            ".rh/briefs/ / .rh/reports/": "what each spawned agent was told; what it reported",
            ".rh/agent-scaffolds.json": "digests of generated role files, so `rh init --force` upgrades untouched ones only",
            ".rh/logs/": "SKILL.md §7 event logs",
            ".rh/notes/": "rh add note files (heading-structured)",
            ".rh/tasks/": "task scratch files",
            ".rh/tmp/": "transient render and prompt scratch",
            ".rh/data/": "project data inputs (datasheets); other project data dirs also belong under .rh/",
            ".rh/.bak/": "timestamped archives written before an overwrite or replacement",
            ".rh/tasks.json": "machine-readable board (idle|working|complete; side tasks carry `side`)",
            ".rh/data.json": "result → script + datasheet(s), hashes of all three (`rh data check`)",
            ".rh/verify.json": "the last clean `rh verify` pass: file, sha256, claims, when (rule 18)",
            ".rh/sides.json": "side projects tracked beside the main board (`rh side`)",
            "~/.config/rh-cli/knowledge.db": "global DB: mistakes/learnings/instructions/maps by topic (`rh learn`) and the user's coding taste (`rh taste`) — not in any project; RH_LEARN_DB overrides",
            ".rh/workflow.drawio": "agent-authored workflow diagram, exported to .rh/workflow.png (rh workflow)",
            ".rh/workflow.mmd": "agent-authored mermaid fallback for the workflow diagram",
            ".rh/workflow.png / .svg": "exported workflow diagram image",
            "src/": "implementation (project root)",
            "results/": "produced numbers + generating script, registered with `rh data add` (project root)",
            "papers/": "downloaded PDFs — keep them, never deleted by rh (project root)",
            "manuscript/ report/ slides/": "deliverable directories when the project uses one (project root)",
        },
        "phases": [{"id": i, "name": n} for i, n in task_mod.PHASES],
        "task_states": list(task_mod.TASK_STATES),
        "env_keys": [
            {"key": k, "kind": kind, "choices": list(choices), "help": h}
            for k, kind, choices, h in config.ENV_SCHEMA
        ],
        "add_targets": list(add_mod.ADD_TARGETS),
        "artifacts": [
            {
                "file": n,
                "phase": artifacts_mod.ARTIFACTS[n]["phase"],
                "owner": artifacts_mod.ARTIFACTS[n]["owner"],
                "purpose": artifacts_mod.ARTIFACTS[n]["purpose"],
            }
            for n in artifacts_mod.names()
        ],
        "info": {
            "command": "rh info <FILE.md>",
            "note": "one clean description per artifact (owner, phase, sections, template, "
            "rules) — read it before writing the file",
        },
        "learn": {
            "command": "rh learn add|search|topics|show|edit|retire|serve ...",
            "note": "cross-project knowledge by --topic slug, in ~/.config/rh-cli/knowledge.db. "
            "Record a real mistake (+fix), a reusable learning, or a helpful user instruction "
            "terse and as it happens (skip trivial edits); search the topic before related work. "
            "Map rows hold problem → steps → variations per approach and may start open. "
            "No delete from an agent: edit corrects, retire --reason supersedes; "
            "`rh learn serve` is the user's local web UI (add/edit/delete).",
            "kinds": list(knowledge_mod.KINDS),
            "db": str(knowledge_mod.db_path()),
            "taste": {
                "command": "rh taste [list] | add | edit | delete",
                "note": "the user's coding taste, one rule per --topic slug, same DB. "
                "At the start of work show the matching rows and ask which apply; "
                "a taste is not an instruction until the user confirms it. "
                "Record a new one only when the user states or confirms it.",
            },
        },
        "spawn": {
            "command": 'rh spawn <role> "<instructions>" [--inline] [--dry-run]',
            "roles": agents_mod.list_roles(root),
            "launch_template": "agents.commands.<role> (falls back to agents.commands.default)",
            "window_template": "agents.spawn — how a parallel agent is opened; blank = "
            "detached process with a log in .rh/logs/",
            "placeholders": list(spawn_mod.PLACEHOLDERS),
            "spawn_placeholders": list(spawn_mod.SPAWN_PLACEHOLDERS),
            "note": "rh never hardcodes a CLI flag: the commands live in .rh/env.json",
        },
        "agent_budget": {
            "1": "Orchestrator wears all hats",
            "2": "Researcher separate",
            "3": "Researcher + Critique separate",
            "4": "Researcher + Critique + Reviewer separate",
        },
    }
    if getattr(args, "json", False):
        ui.json_out(info)
        return 0
    print(ui.banner("rh describe — the map AI agents read"))
    print(f"{ui.colorize('Root:', ui.DIM)} {root}")
    print(f"{ui.colorize('Layout:', ui.BOLD)}")
    for k, v in info["layout"].items():
        print(f"  {ui.colorize(f'{k:24}', ui.CYAN)} {v}")
    print(f"\n{ui.colorize('Phases:', ui.BOLD)}")
    for p in info["phases"]:
        print(f"  {p['id']} {p['name']}")
    print(f"\n{ui.colorize('Env keys (rh env set KEY=VALUE):', ui.BOLD)}")
    for e in info["env_keys"]:
        print(f"  {e['key']} ({e['kind']}{e['choices']}) — {e['help']}")
    print(f"\n{ui.colorize('Add targets:', ui.BOLD)} {info['add_targets']}")
    print(f"\n{ui.colorize('Artifacts (rh info <FILE>):', ui.BOLD)}")
    for a in info["artifacts"]:
        name = ui.colorize(f"{a['file']:17}", ui.CYAN)
        print(f"  {name} {a['phase']:22} {a['owner']}")
    print(f"\n{ui.colorize('Knowledge (rh learn):', ui.BOLD)}")
    print(f"  {info['learn']['command']}")
    print(f"  {info['learn']['note']}")
    print(f"\n{ui.colorize('Taste (rh taste):', ui.BOLD)}")
    print(f"  {info['learn']['taste']['command']}")
    print(f"  {info['learn']['taste']['note']}")
    print(f"\n{ui.colorize('Spawning (commands come from .rh/env.json):', ui.BOLD)}")
    print(
        "  rh resume / rh -r       orchestrator here, model+thinking from "
        "agents.roles.orchestrator"
    )
    print(f'  rh spawn <role> "..."   {", ".join(info["spawn"]["roles"])}')
    print(
        f"  placeholders: {', '.join('{' + p + '}' for p in info['spawn']['placeholders'])}"
        f" (+ {{command}} in agents.spawn)"
    )
    print(f"\n{ui.colorize('Agent budget:', ui.BOLD)}")
    for k, v in info["agent_budget"].items():
        print(f"  count={k} → {v}")
    return 0


@with_root
def cmd_resume(args, root: Path):
    """Run the Orchestrator in THIS terminal, using the command in .rh/env.json."""
    # Cheap path check first: an agent must never be opened against the wrong project.
    if not paths.rh_dir(root).exists():
        print(
            ui.colorize(
                f"✗ not initialized: {root} has no .rh/ — run `rh init` first", ui.RED
            ),
            file=sys.stderr,
        )
        return 1
    env = config.load_env(root)
    gate = config.phase_gate(root, env)
    if not gate["done"][0]:
        print(
            ui.colorize(
                f"✗ phase 0 CONFIG unfinished — {paths.env_json(root)}:", ui.RED
            ),
            file=sys.stderr,
        )
        for problem in gate["problems"]:
            print(f"  - {problem}", file=sys.stderr)
        print(
            "  fix with `rh env set KEY=VALUE ...` (see `rh env list`), then confirm the config",
            file=sys.stderr,
        )
        return 1
    dry = getattr(args, "dry_run", False)
    store = tasks_mod.TaskStore(root)
    # The role file must exist before {agent_file} points at it (init writes it;
    # older projects get the scaffold here). --dry-run writes nothing.
    if not dry:
        agents_mod.write_one(root, "orchestrator")
    extra = getattr(args, "prompt", None) or ""
    if getattr(args, "prompt_file", None):
        try:
            text = Path(args.prompt_file).read_text(encoding="utf-8")
        except OSError as exc:
            print(
                ui.colorize(f"✗ cannot read {args.prompt_file}: {exc}", ui.RED),
                file=sys.stderr,
            )
            return 1
        extra = f"{extra}\n{text}".strip() if extra else text
    # When the launch template wires the role file into the harness system
    # prompt, the first message stays a pure skill-read; otherwise the role file
    # is prepended to it so the Orchestrator knows its job from the get go.
    template, _source = spawn_mod.find_template(env, "orchestrator")
    include_role_file = "{agent_file" not in template
    prompt = resume_mod.build_prompt(
        root, env, gate, store, extra=extra, include_role_file=include_role_file
    )
    prompt_file = paths.rh_dir(root) / "resume-prompt.md"
    if not dry:  # --dry-run writes nothing, not even the prompt file
        prompt_file.parent.mkdir(parents=True, exist_ok=True)
        prompt_file.write_text(prompt + "\n", encoding="utf-8")
    name = env.get("project", {}).get("name") or "untitled"

    # The launch command (model + thinking level included) is written in env.json
    # as agents.commands.orchestrator. Only when no command template exists at all do
    # we fall back to picking a bare binary — and then we persist it.
    plan = spawn_mod.launch_plan(root, env, "orchestrator", prompt, prompt_file)
    if plan["argv"] is None and not dry:
        agent_cli, cli_changed = resume_mod.resolve_agent_cli(
            getattr(args, "cli", None), env, interactive=resume_mod.is_interactive()
        )
        if not agent_cli:
            if plan.get("error"):
                print(ui.colorize(f"✗ {plan['error']}", ui.RED), file=sys.stderr)
            print(
                ui.colorize("✗ no agent CLI found — nothing to spawn", ui.RED),
                file=sys.stderr,
            )
            print(
                ui.colorize(
                    "  add the launch command: rh env set "
                    "agents.commands.orchestrator='pi --model {model} --thinking {thinking}'",
                    ui.DIM,
                ),
                file=sys.stderr,
            )
            return 1
        if cli_changed:
            env.setdefault("agents", {})["cli"] = agent_cli
            config.save_env(root, env)
            print(
                ui.colorize(
                    f"✓ saved to {paths.env_json(root)}: agents.cli={agent_cli}",
                    ui.GREEN,
                )
            )
        plan = spawn_mod.launch_plan(root, env, "orchestrator", prompt, prompt_file)
    if plan["argv"] is None:
        if plan.get("error"):
            print(ui.colorize(f"✗ {plan['error']}", ui.RED), file=sys.stderr)
        for note in plan["notes"]:
            print(ui.colorize(f"⚠ {note}", ui.YELLOW), file=sys.stderr)
        return 1

    if getattr(args, "json", False):
        ui.json_out(
            {
                "root": str(root),
                "role": "orchestrator",
                "argv": plan["argv"],
                "command": shlex.join(plan["argv"]),
                "source": plan["source"],
                "prompt_file": str(prompt_file),
                "prompt": prompt,
                "model": plan["model"],
                "provider": plan["provider"],
                "thinking": plan["thinking"],
                "skills": plan["skills"],
                "notes": plan["notes"],
                "error": plan.get("error", ""),
                "gate": gate,
                "spawned": False,
                "inline": True,
            }
        )
        return 0
    model = (
        f"{plan['provider']}/{plan['model']}"
        if plan["provider"] and plan["model"]
        else plan["model"]
    ) or "env.json default"
    if plan["thinking"]:
        model += f" · thinking {plan['thinking']}"
    print(ui.banner(f"rh resume — {name}", f"project: {root} · this terminal"))
    print(
        f"{ui.colorize('model:', ui.DIM)} {model}"
        f"  {ui.colorize('skills:', ui.DIM)} {', '.join(plan['skills']) or '—'}"
    )
    print(f"{ui.colorize('command:', ui.DIM)} {shlex.join(plan['argv'])}")
    for note in plan["notes"]:
        print(ui.colorize(f"⚠ {note}", ui.YELLOW))
    if dry:
        print()
        print(prompt)
        return 0
    # No prompt echo here: the harness opens with the skill read as its first message.
    print(
        ui.colorize(
            f"  opening the harness (first message: load the skill · prompt: {prompt_file})",
            ui.DIM,
        )
    )
    # Remember this pane so `rh agent done` can push one line back to it. Only
    # now, with a valid argv: a failed exec means the pane is a shell, not an agent.
    addr = notify_mod.record(root, env)
    if addr:
        print(
            ui.colorize(
                f"  completion pushes go to {addr['backend']} pane {addr['pane']}",
                ui.DIM,
            )
        )
    else:
        print(
            ui.colorize(
                "  no backend pane here — finished agents land in `rh agent status` only",
                ui.DIM,
            )
        )
    _started, detail = spawn_mod.exec_argv(root, plan["argv"])
    notify_mod.clear(root)  # exec could not start; the address is a lie now
    # exec replaces this process; reaching here means it could not start
    print(ui.colorize(f"✗ {detail}", ui.RED), file=sys.stderr)
    print(ui.colorize(f"  prompt ready at {prompt_file}", ui.DIM), file=sys.stderr)
    return 1


@with_root
def cmd_doctor(args, root: Path):
    """`rh doctor` — verify what env.json names actually exists on this machine."""
    data = doctor_mod.check(root)
    if getattr(args, "json", False):
        ui.json_out(data)
        return 0 if data["ok"] else 1
    print(ui.banner("Doctor", f"root: {root}"))
    for item in data["checks"]:
        if not item["ok"]:
            mark = ui.colorize("[✗]", ui.RED)
        elif item.get("warn"):
            # advisory: doctor reports it and still exits 0
            mark = ui.colorize("[⚠]", ui.YELLOW)
        else:
            mark = ui.colorize("[✓]", ui.GREEN)
        print(f"  {mark} {item['id']:28} {item['detail']}")
    print()
    print(
        ui.colorize(
            "✓ all named tools present"
            if data["ok"]
            else f"✗ {data['failures']} check(s) failed — fix .rh/env.json or create the named file/binary",
            ui.GREEN if data["ok"] else ui.YELLOW,
        )
    )
    return 0 if data["ok"] else 1


@with_root
def cmd_agent(args, root: Path):
    """`rh agent {list|info|write|status}` — the per-role agent files."""
    role = (getattr(args, "role", None) or "").strip().lower()
    if args.mode == "write" and getattr(args, "refresh_clauses", False):
        roles = (
            [role]
            if role
            else list(
                agents_mod.list_roles(root)
                if paths.rh_dir(root).exists()
                else agents_mod.STARTER_ROLES
            )
        )
        report: dict[str, list[str]] = {}
        for r in roles:
            p, added = agents_mod.write_refreshed(root, r)
            report[r] = added
            if not getattr(args, "json", False):
                if added:
                    print(
                        ui.colorize(f"✓ {p} — {len(added)} change(s) applied", ui.GREEN)
                    )
                    for line in added:
                        print(ui.colorize(f"  + {line}", ui.DIM))
                else:
                    print(ui.colorize(f"↷ {r}: current (nothing missing)", ui.DIM))
        if getattr(args, "json", False):
            ui.json_out({"refreshed": report})
        return 0
    if args.mode == "write":
        if role:
            before = agents_mod.read_role(root, role)
            p = agents_mod.write_one(root, role)
            if getattr(args, "json", False):
                ui.json_out({"written": str(p)})
                return 0
            if before is not None and before == p.read_text(encoding="utf-8"):
                print(ui.colorize(f"↷ kept {p} (edited — not overwritten)", ui.DIM))
            else:
                print(ui.colorize(f"✓ wrote {p}", ui.GREEN))
            return 0
        written = agents_mod.write_all(root)
        if getattr(args, "json", False):
            ui.json_out({"written": [str(x) for x in written]})
            return 0
        if not written:
            print(
                ui.colorize("✓ all role files already exist in .rh/agents/", ui.GREEN)
            )
        for pth in written:
            print(ui.colorize(f"✓ wrote {pth}", ui.GREEN))
        return 0
    if args.mode == "info":
        info = agents_mod.role_file_info(root, role)
        content = agents_mod.read_role(root, role)
        if getattr(args, "json", False):
            ui.json_out({**info, "content": content or ""})
            return 0
        if content is None:
            print(
                ui.colorize(
                    f"⏳ no .rh/agents/{role}.md yet — `rh agent write {role}` scaffolds it; the Orchestrator fills it in with the user.",
                    ui.YELLOW,
                )
            )
            return 0
        print(ui._render(Markdown(content)))
        return 0
    # list: starter roles + files + roles the config gives a launch command
    roles = agents_mod.list_roles(root)
    commands = (config.load_env(root).get("agents") or {}).get("commands") or {}
    if isinstance(commands, dict):
        roles = sorted(
            set(roles) | {str(k).lower() for k in commands if str(k) != "default"}
        )
    if getattr(args, "json", False):
        ui.json_out([agents_mod.role_file_info(root, r) for r in roles])
        return 0
    print(
        ui.banner(
            "Agents",
            ".rh/agents/<role>.md — tailored role files (no role info is hardcoded in rh)",
        )
    )
    for r in roles:
        info = agents_mod.role_file_info(root, r)
        mark = "✓" if info["exists"] else "·"
        print(
            f"  {mark} {ui.colorize(r, ui.CYAN):12} {info['file']} ({'exists' if info['exists'] else f'missing — run `rh agent write {r}`'})"
        )
    print(
        ui.colorize(
            "  Edit the .md files with user approval; env.json holds agents.commands.<role> per role.",
            ui.DIM,
        )
    )
    return 0


def _spawn_terminal(args, root: Path):
    """`rh spawn terminal <command>` — open a plain shell terminal in a new pane."""
    # Still allow --dry-run outside a project for shell/split detection demo
    if not paths.rh_dir(root).exists() and not getattr(args, "dry_run", False):
        print(
            ui.colorize(
                f"✗ not initialized: {root} has no .rh/ — run `rh init` first", ui.RED
            ),
            file=sys.stderr,
        )
        return 1
    env = (
        config.load_env(root)
        if paths.rh_dir(root).exists()
        else config.deep_merge(config.DEFAULT_ENV, {})
    )
    command = " ".join(getattr(args, "text", None) or []).strip()
    if not command:
        print(
            "✗ which command? e.g. rh spawn terminal 'pytest -q' or rh spawn terminal -- python3 -m http.server",
            file=sys.stderr,
        )
        return 2
    plan = spawn_mod.terminal_plan(
        root, env, command, split=getattr(args, "split", None)
    )
    preview = spawn_mod.terminal_preview(root, env, plan)
    if getattr(args, "json", False):
        ui.json_out(
            {
                "root": str(root),
                "terminal": True,
                "argv": plan["argv"],
                "command": preview["command"],
                "mode": preview["mode"],
                "log": preview["log"],
                "shell": plan["shell"],
                "split": plan["split"],
                "notes": plan["notes"],
                "spawned": False,
            }
        )
        return 0
    print(ui.banner("rh spawn terminal", f"project: {root}"))
    print(
        f"{ui.colorize('shell:', ui.DIM)} {plan['shell']}"
        f"  {ui.colorize('split:', ui.DIM)} {plan['split'] or '(not set — ask the user)'}"
        f"  {ui.colorize('mode:', ui.DIM)} {preview['mode']}"
    )
    print(f"{ui.colorize('command:', ui.DIM)} {preview['command']}")
    if preview.get("log"):
        print(f"{ui.colorize('log:', ui.DIM)} {preview['log']}")
    for note in plan["notes"] + preview.get("notes", []):
        print(ui.colorize(f"⚠ {note}", ui.YELLOW))
    if getattr(args, "dry_run", False):
        return 0
    result = spawn_mod.spawn_terminal_now(root, env, plan, preview)
    if result.get("mode") == "pane":
        ok = result.get("returncode", 0) == 0
        print(
            ui.colorize(
                (
                    "✓ opened terminal pane via agents.spawn"
                    if ok
                    else "⚠ agents.spawn failed"
                )
                + f" ({result['command']})",
                ui.GREEN if ok else ui.YELLOW,
            )
        )
    else:
        print(
            ui.colorize(
                f"✓ started terminal pid {result.get('pid')} → {result.get('log', '')}",
                ui.GREEN,
            )
        )
    return 0


def _age(stamp: str) -> str:
    """Human age of an ISO timestamp — how long an agent has been open."""
    try:
        started = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return ""
    secs = max(0.0, (datetime.now(timezone.utc) - started).total_seconds())
    if secs < 90:
        return f"{int(secs)}s"
    if secs < 5400:
        return f"{int(secs // 60)}m"
    return f"{secs / 3600:.1f}h"


def _legacy_spawns(root: Path) -> list[dict]:
    """`spawns.jsonl` rows written before state files existed (no name)."""
    f = paths.logs_dir(root) / "spawns.jsonl"
    if not f.exists():
        return []
    rows = []
    for line in f.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue  # a torn line at the tail of an append-only file
        if isinstance(rec, dict) and not rec.get("name"):
            rec["state"] = "unrecorded"
            rec["outcome"] = ""
            rec["report"] = ""
            rec["name"] = ""
            rows.append(rec)
    return rows


@with_root
def cmd_agent_status(args, root: Path):
    """`rh agent status` — open/done per agent, from `.rh/agents/<name>.json`.

    State files are the answer to "is it done": a spawn record is history, and a
    pane name alone never told anyone whether work was still running.
    """
    rows = agentstate_mod.all_records(root)
    legacy = _legacy_spawns(root)
    if getattr(args, "json", False):
        ui.json_out(rows + legacy)
        return 0
    print(ui.banner("Agent status", f"root: {root}"))
    if not rows and not legacy:
        print(
            ui.colorize(
                "No agents recorded — `rh spawn <role>` writes .rh/agents/<name>.json "
                "from here on; finishing agents run `rh agent done <name>`.",
                ui.DIM,
            )
        )
        return 0
    if rows:
        print(
            ui.table(
                ["agent", "state", "outcome", "report", "age"],
                [
                    [
                        str(r.get("name", "?")),
                        ui.colorize(
                            str(r.get("state", "")),
                            ui.CYAN
                            if r.get("state") == agentstate_mod.OPEN
                            else ui.GREEN,
                        ),
                        str(r.get("outcome") or "—"),
                        str(r.get("report") or "—"),
                        _age(str(r.get("started") or "")),
                    ]
                    for r in rows
                ],
            )
        )
    if legacy:
        print()
        print(
            ui.colorize(
                "Spawn history without a state file (written before `rh agent done`):",
                ui.DIM,
            )
        )
        for r in legacy:
            print(
                ui.colorize(
                    f"  {r.get('role', '?'):12} mode={r.get('mode')} ts={r.get('ts', '')}",
                    ui.DIM,
                )
            )
    open_now = [r for r in rows if r.get("state") == agentstate_mod.OPEN]
    if open_now:
        print()
        print(
            ui.colorize(
                f"{len(open_now)} open — read a finished agent's report at its path; "
                "close an abandoned pane with `rh agent done <name> --outcome closed`.",
                ui.DIM,
            )
        )
    return 0


@with_root
def cmd_agent_done(args, root: Path):
    """`rh agent done <name>` — record an agent's completion, report and all."""
    name = (getattr(args, "name", None) or "").strip()
    outcome = (getattr(args, "outcome", None) or "ok").strip()
    try:
        rec = agentstate_mod.mark_done(
            root, name, report=getattr(args, "report", None), outcome=outcome
        )
    except ValueError as exc:
        print(ui.colorize(f"✗ {exc}", ui.RED), file=sys.stderr)
        return 1
    # Push: one line into the Orchestrator's pane when `rh resume` recorded one.
    # The state file is still the truth; a failed push never fails the close.
    note = notify_mod.send(root, config.load_env(root), rec)
    if getattr(args, "json", False):
        ui.json_out({**rec, "notify": note})
        return 0
    print(
        ui.colorize(
            f"✓ {rec['name']} → {rec['state']}  report: {rec.get('report') or '—'}",
            ui.GREEN if rec["state"] != "closed" else ui.DIM,
        )
    )
    if note["sent"]:
        print(ui.colorize(f"  ✓ Orchestrator notified via {note['via']}", ui.GREEN))
    else:
        print(
            ui.colorize(
                f"  no push: {note['detail']} — `rh agent status` / the report still "
                "carry the outcome",
                ui.DIM,
            )
        )
    return 0


@with_root
def cmd_agent_send(args, root: Path):
    """`rh agent send <name> "<one line>"` — steer one running agent pane."""
    name = (getattr(args, "name", None) or "").strip()
    raw_text = getattr(args, "text", None) or []
    text = (
        " ".join(raw_text) if isinstance(raw_text, (list, tuple)) else str(raw_text)
    ).strip()
    if not name or not text:
        print(
            ui.colorize('✗ rh agent send <name> "<one line>"', ui.RED),
            file=sys.stderr,
        )
        return 2
    env = config.load_env(root)
    result = notify_mod.send_to_agent(root, env, name, text)
    if getattr(args, "json", False):
        ui.json_out({"name": name, **result})
        return 0 if result["sent"] else 1
    if result["sent"]:
        print(
            ui.colorize(
                f"✓ sent to {result.get('name') or name} via {result['via']}",
                ui.GREEN,
            )
        )
        return 0
    print(ui.colorize(f"✗ {result['detail']}", ui.RED), file=sys.stderr)
    return 1


@with_root
def cmd_agent_wait(args, root: Path):
    """`rh agent wait [--name] [--timeout]` — block until open agents report.

    The pull half of the completion contract: a push needs a recorded
    Orchestrator pane, so the marker is always the signal of record and this
    waits on it instead of a spinner. `--timeout 0` waits without a limit.
    """
    name = (getattr(args, "name", None) or "").strip()
    timeout = int(getattr(args, "timeout", None) or 0)
    targets = [name] if name else agentstate_mod.open_names(root)
    if name and agentstate_mod.load(root, name) is None:
        print(
            ui.colorize(
                f"✗ no agent named {name!r} — `rh agent status` lists what is open",
                ui.RED,
            ),
            file=sys.stderr,
        )
        return 2
    if not targets:
        if getattr(args, "json", False):
            ui.json_out({"waited": [], "open": [], "timed_out": False})
            return 0
        print(ui.colorize("No open agents — nothing to wait for.", ui.DIM))
        return 0
    deadline = time.monotonic() + timeout if timeout > 0 else None
    while True:
        still = [
            n
            for n in targets
            if (agentstate_mod.load(root, n) or {}).get("state") == agentstate_mod.OPEN
        ]
        if not still:
            break
        if deadline is not None and time.monotonic() >= deadline:
            break
        time.sleep(1)
    records = [
        agentstate_mod.load(root, n) or {"name": n, "state": "missing"} for n in targets
    ]
    still = [str(r["name"]) for r in records if r.get("state") == agentstate_mod.OPEN]
    if getattr(args, "json", False):
        ui.json_out({"waited": records, "open": still, "timed_out": bool(still)})
        return 1 if still else 0
    for rec in records:
        print(
            f"  {rec.get('name')}: {rec.get('state')}"
            + (f" · outcome {rec['outcome']}" if rec.get("outcome") else "")
            + (f" · report {rec['report']}" if rec.get("report") else "")
        )
    if still:
        print(
            ui.colorize(f"✗ timed out — still open: {', '.join(still)}", ui.YELLOW),
            file=sys.stderr,
        )
        return 1
    return 0


@with_root
def cmd_log_tail(args, root: Path):
    """`rh log tail [N]` — read the newest §7 event log without opening files."""
    logs_dir = paths.logs_dir(root)
    n = int(getattr(args, "n", None) or 20)
    files = (
        sorted(logs_dir.glob("*.md"), key=lambda p: p.stat().st_mtime)
        if logs_dir.is_dir()
        else []
    )
    if getattr(args, "json", False):
        out = []
        for f in files[-n:]:
            out.append({"file": str(f), "text": f.read_text(encoding="utf-8")[:4000]})
        ui.json_out(out)
        return 0
    if not files:
        print(
            ui.colorize(
                "No event logs yet in .rh/logs/ (use `rh add log` per SKILL.md §7).",
                ui.DIM,
            )
        )
        return 0
    for f in files[-n:]:
        print(ui.colorize(f"=== {f.name} ===", ui.BOLD))
        print(f.read_text(encoding="utf-8")[:2000])
        print()
    return 0


@with_root
def cmd_handoff(args, root: Path):
    """`rh handoff [--clear]` — show (or empty) the next-session handoff.

    The Orchestrator writes `.rh/HANDOFF.md` at the end of a session: what the
    next session must do first. rh never generates it from STATUS/PLAN — a
    handoff is a decision, not a dump. `--clear` empties it after it was read.
    """
    dest = paths.rh_dir(root) / "HANDOFF.md"
    if not paths.rh_dir(root).exists():
        print(
            ui.colorize(
                f"✗ not initialized: {root} has no .rh/ — run `rh init` first", ui.RED
            ),
            file=sys.stderr,
        )
        return 1
    if getattr(args, "clear", False) and not getattr(args, "dry_run", False):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("", encoding="utf-8")
    try:
        text = dest.read_text(encoding="utf-8")
    except OSError:
        text = ""
    pending = bool(text.strip())
    unknown = tasks_mod.unknown_task_ids(root, text) if pending else []
    if getattr(args, "json", False):
        ui.json_out(
            {
                "file": str(dest),
                "pending": pending,
                "text": text if pending else "",
                "unknown_task_ids": unknown,
                "cleared": bool(getattr(args, "clear", False)),
            }
        )
        return 0
    if getattr(args, "clear", False):
        print(ui.colorize(f"✓ cleared {dest} — read it first next time", ui.GREEN))
        return 0
    if not pending:
        print(
            ui.colorize(
                f"{dest} is empty — nothing handed to the next session.",
                ui.DIM,
            )
        )
        return 0
    print(ui.colorize(f"=== {dest} (next session) ===", ui.BOLD))
    print(text.rstrip())
    if unknown:
        print(
            ui.colorize(
                "⚠ names task(s) not on the board: "
                + ", ".join(unknown)
                + " — create them or fix the id (`rh tasks info <id>`)",
                ui.YELLOW,
            )
        )
    return 0


@with_root
def cmd_checklist(args, root: Path):
    """`rh checklist` — recompute `.rh/CHECKLIST.md` from disk, manual ticks kept.

    The checklist is the Orchestrator's to-do list, so keeping it current must not
    cost `rh init --force` (which archives env.json/tasks.json). Nothing else is
    written.
    """
    if not paths.rh_dir(root).exists():
        print(
            ui.colorize(
                f"✗ not initialized: {root} has no .rh/ — run `rh init` first", ui.RED
            ),
            file=sys.stderr,
        )
        return 1
    dest, data = checklist_mod.write_checklist(root)
    if getattr(args, "json", False):
        ui.json_out({"file": str(dest), **data})
        return 0
    print(
        ui.colorize(
            f"✓ {dest} — {data['pending']} pending · {data['phase_name']}", ui.GREEN
        )
    )
    for item in data["items"]:
        if item["status"] == "pending":
            print(f"  [ ] {item['id']}  {item['label']}")
    return 0


@with_root
def cmd_spawn(args, root: Path):
    """`rh spawn <role|terminal> [instructions]` — open a role agent or a shell terminal."""
    if (args.agent or "").strip().lower() == "terminal":
        return _spawn_terminal(args, root)
    if not paths.rh_dir(root).exists():
        print(
            ui.colorize(
                f"✗ not initialized: {root} has no .rh/ — run `rh init` first", ui.RED
            ),
            file=sys.stderr,
        )
        return 1
    env = config.load_env(root)
    role = (args.agent or "").strip().lower()
    if not role:
        known_roles = agents_mod.list_roles(root)
        print("✗ which role? " + " | ".join(known_roles), file=sys.stderr)
        return 2
    commands = (env.get("agents") or {}).get("commands") or {}
    known = set(agents_mod.list_roles(root)) | (
        {str(k).lower() for k in commands} if isinstance(commands, dict) else set()
    )
    if role not in known:
        print(
            ui.colorize(
                f"✗ unknown role {role!r} — roles come from .rh/agents/<role>.md and agents.commands.<role>",
                ui.RED,
            ),
            file=sys.stderr,
        )
        print(
            ui.colorize(
                f"  define your own: rh env set agents.commands.{role}='pi --model {{model}} --append-system-prompt {{agent_file}} {{prompt}}' "
                f"and write .rh/agents/{role}.md (rh agent write {role} scaffolds it)",
                ui.DIM,
            ),
            file=sys.stderr,
        )
        return 2
    extra = " ".join(getattr(args, "text", None) or []).strip()
    if getattr(args, "prompt", None):
        extra = f"{extra}\n{args.prompt}".strip() if extra else args.prompt
    if getattr(args, "prompt_file", None):
        try:
            text = Path(args.prompt_file).read_text(encoding="utf-8")
        except OSError as exc:
            print(
                ui.colorize(f"✗ cannot read {args.prompt_file}: {exc}", ui.RED),
                file=sys.stderr,
            )
            return 1
        extra = f"{extra}\n{text}".strip() if extra else text
    name = env.get("project", {}).get("name") or "untitled"
    store = tasks_mod.TaskStore(root)
    # The board task this agent works: `--task` pins the link, and the task's
    # deliverable is then the report this spawn derives (a task pointed at a
    # previous agent's report goes stale the moment that agent closes).
    task_id = str(getattr(args, "task", None) or "").strip()
    task: dict | None = None
    if task_id:
        task = store.get(task_id)
        if task is None:
            print(f"✗ no task {task_id} — `rh tasks` lists the board", file=sys.stderr)
            return 2
        if str(task.get("owner") or "").lower() != role:
            print(
                ui.colorize(
                    f"✗ {task_id} is owned by {task.get('owner') or '?'}, not {role} — "
                    "fix the owner first (`rh tasks set <id> --owner " + role + "`)",
                    ui.RED,
                ),
                file=sys.stderr,
            )
            return 2
    # Budget: agents.count is a ceiling on concurrent agents (SKILL.md §5).
    budget = int((env.get("agents") or {}).get("count") or 1)
    running = spawn_mod.running_count(root)
    if running >= budget and not getattr(args, "force", False):
        open_now = agentstate_mod.open_names(root)
        detail = f" open: {', '.join(open_now)}" if open_now else ""
        print(
            ui.colorize(
                f"✗ agents.count={budget} reached ({running} open){detail} — "
                "close one with `rh agent done <name> --outcome closed` (rule 13) or pass --force",
                ui.RED,
            ),
            file=sys.stderr,
        )
        return 1
    # Derive the name and write the brief under the project lock: two concurrent
    # spawns of one role must not derive the same name (both panes would share
    # one brief and one identity). The brief itself reserves the name —
    # `derive_name` counts brief files as well as state files.
    with paths.locked(root):
        agent_name = spawn_mod.derive_name(
            root, env, role, getattr(args, "name", None) or ""
        )
        brief = agentstate_mod.brief_path(root, agent_name)
        brief_rel = f"{paths.RH_DIR}/briefs/{agent_name}.md"
        report_rel = f"{paths.RH_DIR}/reports/{agent_name}.md"
        prompt = spawn_mod.build_role_prompt(
            root,
            env,
            role,
            store,
            extra=extra,
            agent_name=agent_name,
            task_id=task["id"] if task else "",
        )
        if not getattr(args, "dry_run", False):  # --dry-run writes nothing
            brief.parent.mkdir(parents=True, exist_ok=True)
            brief.write_text(prompt + "\n", encoding="utf-8")
            (paths.rh_dir(root) / "reports").mkdir(parents=True, exist_ok=True)
    if task is not None and not getattr(args, "dry_run", False):
        # `rh spawn <role> --task <id>`: point an empty/report-only task at the
        # new report, but never replace a real result/figure deliverable with a
        # report (a blocked report must not satisfy a result task).
        declared = preflight_mod.deliverable_paths(task.get("deliverable"))
        report_only = not declared or all(
            p.replace("\\", "/").startswith(f"{paths.RH_DIR}/reports/")
            for p in declared
        )
        if report_only:
            try:
                task = store.set_fields(task["id"], deliverable=report_rel)
            except (KeyError, ValueError) as exc:
                print(ui.colorize(f"✗ {exc}", ui.RED), file=sys.stderr)
                return 1
    # One line, so a long brief is never pasted (and never half-pasted) by hand:
    # the harness submits this itself, and the agent reads the file.
    launch = f"Read {brief_rel} and execute it."
    plan = spawn_mod.launch_plan(root, env, role, launch, brief, agent_name=agent_name)
    plan["brief"] = brief_rel
    plan["report"] = report_rel
    if plan["argv"] is None:
        if plan.get("error"):
            print(ui.colorize(f"✗ {plan['error']}", ui.RED), file=sys.stderr)
        for note in plan["notes"]:
            print(ui.colorize(f"⚠ {note}", ui.YELLOW), file=sys.stderr)
        return 1
    preview = spawn_mod.spawn_preview(root, env, role, plan)
    notes = plan["notes"] + preview["notes"]
    if getattr(args, "json", False):
        ui.json_out(
            {
                "root": str(root),
                "role": role,
                "agent_name": agent_name,
                "argv": plan["argv"],
                "command": preview["command"],
                "mode": preview["mode"],
                "log": preview["log"],
                "source": plan["source"],
                "spawn_source": preview.get("source", ""),
                "brief": brief_rel,
                "report": report_rel,
                "launch": launch,
                "prompt_file": str(brief),
                "prompt": prompt,
                "model": plan["model"],
                "provider": plan["provider"],
                "thinking": plan["thinking"],
                "skills": plan["skills"],
                "agents_count": (env.get("agents") or {}).get("count"),
                "task": task["id"] if task else "",
                "notes": notes,
                "error": plan.get("error", ""),
                "spawned": False,
            }
        )
        return 0
    model = (
        f"{plan['provider']}/{plan['model']}"
        if plan["provider"] and plan["model"]
        else plan["model"]
    ) or "env.json default"
    if plan["thinking"]:
        model += f" · thinking {plan['thinking']}"
    print(ui.banner(f"rh spawn — {role}", f"project: {root} · {name}"))
    print(
        f"{ui.colorize('agent:', ui.DIM)} {agent_name}"
        f"  {ui.colorize('brief:', ui.DIM)} {brief_rel}"
        f"  {ui.colorize('report:', ui.DIM)} {report_rel}"
    )
    print(
        f"{ui.colorize('model:', ui.DIM)} {model}"
        f"  {ui.colorize('skills:', ui.DIM)} {', '.join(plan['skills']) or '—'}"
        f"  {ui.colorize('agents.count:', ui.DIM)} {(env.get('agents') or {}).get('count')}"
    )
    print(
        f"{ui.colorize('mode:', ui.DIM)} {preview['mode']}"
        f"  {ui.colorize('via', ui.DIM)} "
        f"{preview.get('source') or plan['source'] or 'agents.cli'}"
    )
    print(f"{ui.colorize('command:', ui.DIM)} {preview['command']}")
    print(f"{ui.colorize('launch:', ui.DIM)} {launch}")
    if preview["log"]:
        print(f"{ui.colorize('log:', ui.DIM)} {preview['log']}")
    for note in notes:
        print(ui.colorize(f"⚠ {note}", ui.YELLOW))
    if getattr(args, "dry_run", False):  # the brief itself is the useful preview
        print()
        print(prompt)
        return 0
    print()
    if getattr(args, "inline", False):
        _started, detail = spawn_mod.exec_argv(root, plan["argv"])
        print(ui.colorize(f"✗ {detail}", ui.RED), file=sys.stderr)
        print(ui.colorize(f"  brief ready at {brief_rel}", ui.DIM), file=sys.stderr)
        return 1
    result = spawn_mod.spawn_now(root, env, role, plan)
    if result["mode"] == "pane":
        ok = result.get("returncode", 0) == 0
        print(
            ui.colorize(
                (
                    f"✓ opened pane via {preview.get('source') or 'agents.spawn'}"
                    if ok
                    else "⚠ the pane command failed"
                )
                + f" ({result['command']})",
                ui.GREEN if ok else ui.YELLOW,
            )
        )
    else:
        print(
            ui.colorize(
                f"✓ started pid {result.get('pid')} → {result['log']}", ui.GREEN
            )
        )
    print(
        ui.colorize(
            f"  record it in STATUS.md as {agent_name}; when it is done read "
            f"`rh agent status`, and close it (rule 13).",
            ui.DIM,
        )
    )
    return 0


def _short(text: str, limit: int = 88) -> str:
    """First sentence of a purpose, trimmed — for one-line tables."""
    sentence = text.split(". ")[0].rstrip(".")
    return sentence if len(sentence) <= limit else sentence[: limit - 1].rstrip() + "…"


@with_root
def cmd_preflight(args, root: Path):
    """`rh preflight` — reconcile phase, board and artifacts before asking anything."""
    data = preflight_mod.check(root)
    if getattr(args, "json", False):
        ui.json_out(data)
        return 0 if data["ok"] else 1
    print(ui.banner("Preflight", f"root: {root}"))
    src = data["sources"]
    print(ui.colorize(f"precedence: {data['precedence']}", ui.DIM))
    print(
        f"  board {src['board']['phase_name']}"
        f"  · STATUS.md phase {src['status']['phase']} step {src['status']['step'] or '—'}"
        f"  · artifacts {src['artifacts']['phase_name'] or '(none yet)'}"
    )
    print()
    if not data["findings"]:
        print(ui.colorize("✓ nothing contradictory — go on.", ui.GREEN))
        return 0
    for f in data["findings"]:
        if f["waived"]:
            mark = ui.colorize("[waived]", ui.DIM)
        elif f["severity"] == "error":
            mark = ui.colorize("[✗]", ui.RED)
        else:
            mark = ui.colorize("[⚠]", ui.YELLOW)
        rule = f" (rule {f['rule']})" if f["rule"] else ""
        print(f"  {mark} {f['source']}: {f['message']}{rule}")
    print()
    if data["fix_first"]:
        print(
            ui.colorize(
                f"fix first: {data['fix_first']} — a stale source is a defect fixed at "
                "session start, not state to inherit (a rule-11 waiver is the only excuse)",
                ui.YELLOW,
            )
        )
    return 0 if data["ok"] else 1


@with_root
def cmd_verify(args, root: Path):
    """`rh verify` — every claim's evidence line, and its numbers against those files."""
    data = verify_mod.check(root, files=getattr(args, "files", None) or None)
    strict = bool(getattr(args, "strict", False))
    has_advisory = any(f["type"] == "no-evidence" for f in data["findings"])
    failed = (not data["ok"]) or (strict and has_advisory)
    stale = (
        data["stamp"] if data["stamp"] and not data["stamp"].get("current") else None
    )
    # a clean run is the pass, and it records the bytes it read: the phase-8 gate
    # trusts a digest, never a recollection (rule 18)
    if not failed and not has_advisory and data["sha256"]:
        verify_mod.write_stamp(root, data)
    if getattr(args, "json", False):
        ui.json_out({**data, "strict": strict, "failed": failed})
        return 1 if failed else 0
    print(ui.banner("Verify — claims against their evidence", data["file"]))
    if data["message"]:
        print(ui.colorize(data["message"], ui.DIM))
        return 0
    if stale:
        print(
            ui.colorize(
                f"a pass on {stale.get('when', '?')} covered different bytes "
                f"({str(stale.get('sha256'))[:12]}) — this run supersedes it.",
                ui.YELLOW,
            )
        )
    sources_n = len(data.get("sources") or [data["file"]])
    print(
        ui.colorize(
            f"{data['claims']} claim block(s) across {sources_n} source file(s); each "
            "`evidence:` line is checked, and every number in a claim must appear in a cited file.",
            ui.DIM,
        )
    )
    if not data["findings"]:
        print(
            ui.colorize(
                "✓ every claim is paired with a file that carries it.", ui.GREEN
            )
        )
        print(ui.colorize(f"  recorded pass for {data['sha256'][:12]}", ui.DIM))
        return 0
    multi = len(data.get("sources") or []) > 1
    for f in data["findings"]:
        if f["type"] == "no-evidence":
            mark = ui.colorize("[⚠]", ui.YELLOW)
        else:
            mark = ui.colorize("[✗]", ui.RED)
        where = (
            f"{f.get('file')}:{f['line']}"
            if multi and f.get("file")
            else f"line {f['line']}"
        )
        print(f"  {mark} {where}: {f['message']} (rule 7)")
    print()
    if has_advisory and not strict:
        print(
            ui.colorize(
                "claims without evidence are advisory here — `rh verify --strict` fails them, "
                "and that is the phase-8 gate. Nothing was recorded: only a clean run passes.",
                ui.DIM,
            )
        )
    return 1 if failed else 0


@with_root
def cmd_info(args, root: Path):
    """`rh info [FILE]` — what that artifact is for, who owns it, its sections."""
    names = artifacts_mod.names()
    if not args.name:
        if getattr(args, "json", False):
            ui.json_out(
                [
                    {
                        "file": n,
                        "phase": artifacts_mod.ARTIFACTS[n]["phase"],
                        "owner": artifacts_mod.ARTIFACTS[n]["owner"],
                        "purpose": artifacts_mod.ARTIFACTS[n]["purpose"],
                    }
                    for n in names
                ]
            )
            return 0
        print(ui.banner("Artifacts", "rh info <FILE.md> for the full description"))
        rows = [
            [
                n,
                artifacts_mod.ARTIFACTS[n]["phase"],
                artifacts_mod.ARTIFACTS[n]["owner"],
                _short(artifacts_mod.ARTIFACTS[n]["purpose"]),
            ]
            for n in names
        ]
        print(ui.table(["file", "phase", "owner", "what it is"], rows))
        return 0
    key = artifacts_mod.resolve(args.name)
    if key is None:
        print(
            ui.colorize(
                f"✗ unknown artifact {args.name!r} — known: {', '.join(names)}", ui.RED
            ),
            file=sys.stderr,
        )
        return 1
    spec = artifacts_mod.ARTIFACTS[key]
    path = paths.artifact_read_path(root, key)
    if key == "DELIVERABLE":
        # the contract is shared; the configured kind names the actual source
        path, _fmt = verify_mod.candidate(root)
    exists = path.exists()
    if getattr(args, "json", False):
        ui.json_out(
            {
                "file": key,
                "path": str(path),
                "exists": exists,
                **(
                    {"kind": config.deliverable_kind(config.load_env(root))}
                    if key == "DELIVERABLE"
                    else {}
                ),
                **spec,
            }
        )
        return 0
    if getattr(args, "template", False):
        print(spec["template"])
        return 0
    print(ui.banner(key, f"{spec['phase']} · owner: {spec['owner']}"))
    print(spec["purpose"])
    print()
    if key == "DELIVERABLE":
        env = config.load_env(root)
        print(
            f"{ui.colorize('kind:', ui.DIM)} {config.deliverable_kind(env)}"
            f"  {ui.colorize('file:', ui.DIM)} {path.name}"
            f"  (`rh env set project.deliverable=...`)"
        )
    print(
        f"{ui.colorize('location:', ui.DIM)} {spec['location']}"
        f"  {ui.colorize('now:', ui.DIM)} {path} ({'exists' if exists else 'not created yet'})"
    )
    print(f"{ui.colorize('consumers:', ui.DIM)} {spec['consumers']}")
    print()
    print(ui.colorize("Sections it must have:", ui.BOLD))
    for section in spec["sections"]:
        print(f"  - {section}")
    print()
    print(ui.colorize("Rules that bite here:", ui.BOLD))
    for rule in spec["rules"]:
        print(f"  - {rule}")
    print()
    print(ui.colorize(f"Template (`rh info {key} --template`):", ui.BOLD))
    print(spec["template"])
    return 0


def cmd_skill_install(args):
    """Copy the bundled research-helper skill into a user skills directory."""
    from importlib import resources

    dest = (
        Path(args.dest).expanduser()
        if args.dest
        else Path.home() / ".agents" / "skills" / "research-helper"
    )
    src = resources.files("rh").joinpath("skills", "research-helper")
    if not src.is_dir():
        print("✗ this build does not bundle the skill", file=sys.stderr)
        return 1
    if dest.exists() and any(dest.iterdir()) and not args.force:
        print(f"✗ {dest} already exists — pass --force to overwrite", file=sys.stderr)
        return 1
    dest.mkdir(parents=True, exist_ok=True)
    files = 0
    for entry in src.iterdir():
        if entry.is_file():
            (dest / entry.name).write_bytes(entry.read_bytes())
            files += 1
    if getattr(args, "json", False):
        ui.json_out({"installed": str(dest), "files": files})
        return 0
    print(ui.colorize(f"✓ installed skill to {dest}", ui.GREEN))
    default_dest = Path.home() / ".agents" / "skills" / "research-helper"
    if dest != default_dest:
        print(
            ui.colorize(
                f"  note: pi discovers skills under {default_dest.parent}/", ui.DIM
            )
        )
    return 0


# ---- CLI surface (typer) ----------------------------------------------------
#
# Handlers above still take an argparse-style namespace; these thin wrappers
# adapt typer's typed parameters onto that namespace so command bodies stay
# untouched. Every command declares --root/--json itself, because click does
# not pass a parent group's options down to its subcommands.

RootOpt = Annotated[
    str | None,
    typer.Option("--root", help="project root (default: walk up for .rh/, else cwd)"),
]
JsonOpt = Annotated[bool, typer.Option("--json", help="machine-readable JSON output")]


def _globals(ctx: typer.Context, root: str | None, as_json: bool) -> SimpleNamespace:
    """Global options merged with whatever an outer group already accepted.

    Click does not pass a group's options to its subcommands, so every command
    and every group re-declares --root/--json and merges them here; the root
    command's values are the base case.
    """
    base = ctx.obj if ctx.obj is not None else SimpleNamespace(root=None, json=False)
    return SimpleNamespace(root=root or base.root, json=as_json or base.json)


def _ns(ctx: typer.Context, root: str | None, as_json: bool, **kw) -> SimpleNamespace:
    return SimpleNamespace(**_globals(ctx, root, as_json).__dict__, **kw)


def _group_globals(
    ctx: typer.Context, root: RootOpt = None, as_json: JsonOpt = False
) -> None:
    """Group-level --root/--json, so `rh env --root X show` works too."""
    ctx.obj = _globals(ctx, root, as_json)


def _pick(value, allowed, name: str):
    """Reject a value outside `allowed` as a usage error (help + exit 2)."""
    if value is not None and value not in allowed:
        raise typer.BadParameter(
            f"{value!r} is not one of: {', '.join(allowed)}", param_hint=f"--{name}"
        )
    return value


def _version_call(value: bool) -> None:
    if value:
        print(f"rh {__version__}")
        raise typer.Exit()


app = typer.Typer(
    add_completion=False,
    no_args_is_help=False,
    help="research-helper CLI — orchestrate a research project end to end",
)


@app.callback()
def _root(
    ctx: typer.Context,
    root: RootOpt = None,
    as_json: JsonOpt = False,
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            is_eager=True,
            callback=_version_call,
            help="show the version and exit",
        ),
    ] = False,
):
    _group_globals(ctx, root, as_json)


@app.command(
    "init",
    help="create .rh/ layout (non-destructive; --force/--clean archive first, --dry-run previews)",
)
def init(
    ctx: typer.Context,
    root: RootOpt = None,
    as_json: JsonOpt = False,
    clean: Annotated[bool, typer.Option("--clean")] = False,
    force: Annotated[bool, typer.Option("--force")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
    non_interactive: Annotated[bool, typer.Option("--non-interactive")] = False,
):
    raise typer.Exit(
        cmd_init(
            _ns(
                ctx,
                root,
                as_json,
                clean=clean,
                force=force,
                dry_run=dry_run,
                non_interactive=non_interactive,
            )
        )
    )


env_app = typer.Typer(help="environment config", no_args_is_help=False)
app.add_typer(env_app, name="env")


@env_app.callback()
def env_root(ctx: typer.Context, root: RootOpt = None, as_json: JsonOpt = False):
    _group_globals(ctx, root, as_json)


@env_app.command("show", help="print the config as a table, validated")
def env_show(ctx: typer.Context, root: RootOpt = None, as_json: JsonOpt = False):
    raise typer.Exit(cmd_env_show(_ns(ctx, root, as_json)))


@env_app.command("list", help="every settable key, type, choices, help")
def env_list(ctx: typer.Context, root: RootOpt = None, as_json: JsonOpt = False):
    raise typer.Exit(cmd_env_list(_ns(ctx, root, as_json)))


@env_app.command("set", help="write KEY=VALUE ... into .rh/env.json")
def env_set(
    ctx: typer.Context,
    pairs: Annotated[list[str] | None, typer.Argument()] = None,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    raise typer.Exit(cmd_env_set(_ns(ctx, root, as_json, pairs=pairs or [])))


@app.command("add", help="append under heading/DOI")
def add(
    ctx: typer.Context,
    target: Annotated[
        str,
        typer.Argument(
            help="note|literature|layout|gaps|problem|plan|status|manuscript|task|log"
        ),
    ],
    heading: Annotated[str, typer.Argument(help="heading or DOI")],
    message: Annotated[str | None, typer.Option("-m", "--message")] = None,
    file: Annotated[str | None, typer.Option("--file")] = None,
    role: Annotated[str | None, typer.Option("--role")] = None,
    title: Annotated[str | None, typer.Option("--title")] = None,
    task_id: Annotated[str | None, typer.Option("--id")] = None,
    phase: Annotated[int | None, typer.Option("--phase")] = None,
    owner: Annotated[str, typer.Option("--owner")] = "researcher",
    state: Annotated[str, typer.Option("--state")] = "idle",
    deliverable: Annotated[str, typer.Option("--deliverable")] = "",
    verify: Annotated[str, typer.Option("--verify")] = "",
    depends_on: Annotated[str, typer.Option("--depends-on")] = "",
    kind: Annotated[str, typer.Option("--kind")] = "build",
    subtask: Annotated[list[str] | None, typer.Option("--subtask")] = None,
    side: Annotated[
        str | None, typer.Option("--side", help="track this task under a side project")
    ] = None,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    _pick(target, tuple(add_mod.ADD_TARGETS), "target")
    _pick(state, tasks_mod.TASK_STATES, "state")
    _pick(kind, ("build", "spike"), "kind")
    raise typer.Exit(
        cmd_add(
            _ns(
                ctx,
                root,
                as_json,
                target=target,
                heading=heading,
                message=message,
                file=file,
                role=role,
                title=title,
                id=task_id,
                phase=phase,
                owner=owner,
                state=state,
                deliverable=deliverable,
                verify=verify,
                depends_on=depends_on,
                kind=kind,
                subtask=subtask or [],
                side=side,
            )
        )
    )


@app.command("search", help="local search (rg or python)")
def search(
    ctx: typer.Context,
    query: Annotated[str, typer.Argument()],
    max_hits: Annotated[int, typer.Option("--max")] = 40,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    raise typer.Exit(cmd_search(_ns(ctx, root, as_json, query=query, max=max_hits)))


tasks_app = typer.Typer(
    help="task board + progress; `rh tasks set <id> <state>`, `info`, `rm`, `reorder`",
    no_args_is_help=False,
)
app.add_typer(tasks_app, name="tasks")


@tasks_app.callback(invoke_without_command=True)
def tasks_board(
    ctx: typer.Context,
    phase: Annotated[int | None, typer.Option("--phase")] = None,
    state: Annotated[str | None, typer.Option("--state")] = None,
    cancelled: Annotated[
        bool, typer.Option("-c", "--cancelled", help="show cancelled tasks only")
    ] = False,
    side: Annotated[
        str | None, typer.Option("--side", help="show one side project's tasks")
    ] = None,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    _pick(state, tasks_mod.TASK_STATES, "state")
    # Merge now: a subcommand (`tasks phase`, `tasks set`) inherits ctx.obj, and
    # without this it would fall back to the cwd's project.
    ctx.obj = _globals(ctx, root, as_json)
    if ctx.invoked_subcommand is not None:
        return
    raise typer.Exit(
        cmd_tasks(
            _ns(
                ctx,
                root,
                as_json,
                phase=phase,
                state=state,
                cancelled=cancelled,
                side=side,
            )
        )
    )


@tasks_app.command(
    "set", help="change a task's state, or correct its deliverable/verify/owner/title"
)
def tasks_set(
    ctx: typer.Context,
    task_id: Annotated[str, typer.Argument(metavar="ID")],
    state: Annotated[str | None, typer.Argument(metavar="[STATE]")] = None,
    phase: Annotated[
        int | None, typer.Option("--phase", help="move the task to another phase (0-9)")
    ] = None,
    deliverable: Annotated[
        str | None,
        typer.Option("--deliverable", help="correct the declared deliverable path"),
    ] = None,
    verify: Annotated[
        str | None,
        typer.Option("--verify", help="correct the verification command or check"),
    ] = None,
    owner: Annotated[str | None, typer.Option("--owner")] = None,
    title: Annotated[str | None, typer.Option("--title")] = None,
    risk: Annotated[str | None, typer.Option("--risk")] = None,
    timebox: Annotated[str | None, typer.Option("--timebox")] = None,
    kind: Annotated[str | None, typer.Option("--kind")] = None,
    reason: Annotated[
        str | None,
        typer.Option(
            "--reason",
            help="why the declared value was wrong (recorded in STATUS-ready form)",
        ),
    ] = None,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    _pick(state, tasks_mod.TASK_STATES, "state")
    fields = {
        k: v
        for k, v in (
            ("phase", phase),
            ("deliverable", deliverable),
            ("verify", verify),
            ("owner", owner),
            ("title", title),
            ("risk", risk),
            ("timebox", timebox),
            ("kind", kind),
        )
        if v is not None
    }
    raise typer.Exit(
        cmd_task_set(
            _ns(
                ctx,
                root,
                as_json,
                id=task_id,
                state=state,
                fields=fields,
                reason=reason or "",
            )
        )
    )


@tasks_app.command("info", help="show one task or subtask in full")
def tasks_info(
    ctx: typer.Context,
    task_id: Annotated[str, typer.Argument(metavar="ID")],
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    raise typer.Exit(cmd_task_info(_ns(ctx, root, as_json, id=task_id)))


@tasks_app.command("rm", help="remove a task (with its subtasks) or one subtask")
def tasks_rm(
    ctx: typer.Context,
    task_id: Annotated[str, typer.Argument(metavar="ID")],
    force: Annotated[
        bool,
        typer.Option("--force", help="remove working work or a task others depend on"),
    ] = False,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    raise typer.Exit(cmd_task_remove(_ns(ctx, root, as_json, id=task_id, force=force)))


@tasks_app.command("reorder", help="move a task before/after another in the same phase")
def tasks_reorder(
    ctx: typer.Context,
    task_id: Annotated[str, typer.Argument(metavar="ID")],
    before: Annotated[str | None, typer.Option("--before", metavar="ID")] = None,
    after: Annotated[str | None, typer.Option("--after", metavar="ID")] = None,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    raise typer.Exit(
        cmd_task_reorder(
            _ns(ctx, root, as_json, id=task_id, before=before, after=after)
        )
    )


@tasks_app.command("phase", help="show the phase and its exit gate, or set it (gated)")
def tasks_phase(
    ctx: typer.Context,
    phase: Annotated[
        str | None, typer.Argument(metavar="[0-9]", help="phase to enter (gated)")
    ] = None,
    force: Annotated[
        bool,
        typer.Option(
            "--force", help="jump despite unmet gates (waiver goes in STATUS.md)"
        ),
    ] = False,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    _pick(phase, tuple("0123456789"), "phase")
    raise typer.Exit(
        cmd_phase_set(
            _ns(
                ctx,
                root,
                as_json,
                phase=int(phase) if phase is not None else None,
                force=force,
            )
        )
    )


@app.command("status", help="project status")
def status(ctx: typer.Context, root: RootOpt = None, as_json: JsonOpt = False):
    raise typer.Exit(cmd_status(_ns(ctx, root, as_json)))


@app.command(
    "workflow", help="display the agent-authored .rh/workflow.drawio (or .mmd)"
)
def workflow_cmd(
    ctx: typer.Context,
    tools: Annotated[bool, typer.Option("--tools")] = False,
    png: Annotated[bool, typer.Option("--png")] = False,
    svg: Annotated[bool, typer.Option("--svg")] = False,
    no_render: Annotated[bool, typer.Option("--no-render")] = False,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    raise typer.Exit(
        cmd_workflow(
            _ns(
                ctx,
                root,
                as_json,
                tools=tools,
                png=png,
                svg=svg,
                no_render=no_render,
            )
        )
    )


@app.command("describe", help="AI map of the tool")
def describe(ctx: typer.Context, root: RootOpt = None, as_json: JsonOpt = False):
    raise typer.Exit(cmd_describe(_ns(ctx, root, as_json)))


@app.command(
    "resume", help="run the orchestrator here (model + thinking from .rh/env.json)"
)
def resume(
    ctx: typer.Context,
    cli: Annotated[str | None, typer.Option("--cli")] = None,
    prompt: Annotated[str | None, typer.Option("--prompt")] = None,
    prompt_file: Annotated[str | None, typer.Option("--prompt-file")] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    raise typer.Exit(
        cmd_resume(
            _ns(
                ctx,
                root,
                as_json,
                cli=cli,
                prompt=prompt,
                prompt_file=prompt_file,
                dry_run=dry_run,
            )
        )
    )


@app.command(
    "spawn", help="open a role agent with the env.json command, or a shell terminal"
)
def spawn(
    ctx: typer.Context,
    agent: Annotated[str, typer.Argument(help="role, or 'terminal' for a shell pane")],
    text: Annotated[
        list[str] | None, typer.Argument(help="instructions, or the shell command")
    ] = None,
    prompt: Annotated[str | None, typer.Option("--prompt")] = None,
    prompt_file: Annotated[str | None, typer.Option("--prompt-file")] = None,
    inline: Annotated[bool, typer.Option("--inline")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
    split: Annotated[str | None, typer.Option("--split")] = None,
    force: Annotated[bool, typer.Option("--force")] = False,
    agent_name: Annotated[
        str | None,
        typer.Option(
            "--name",
            help="force the agent-name suffix; uniqueness is automatic (`-2`, `-3` …)",
        ),
    ] = None,
    task: Annotated[
        str | None,
        typer.Option(
            "--task",
            help="board task this agent works; its deliverable becomes the derived report path",
        ),
    ] = None,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    _pick(split, ("vertical", "horizontal", "window"), "split")
    raise typer.Exit(
        cmd_spawn(
            _ns(
                ctx,
                root,
                as_json,
                agent=agent,
                text=text or [],
                prompt=prompt,
                prompt_file=prompt_file,
                inline=inline,
                dry_run=dry_run,
                split=split,
                force=force,
                name=agent_name,
                task=task,
            )
        )
    )


@app.command(
    "doctor",
    help="verify the binaries, shells, templates and role files env.json names",
)
def doctor(ctx: typer.Context, root: RootOpt = None, as_json: JsonOpt = False):
    raise typer.Exit(cmd_doctor(_ns(ctx, root, as_json)))


agent_app = typer.Typer(
    help="role files and running agents: list, info, write, status, done, send, wait",
    no_args_is_help=False,
)
app.add_typer(agent_app, name="agent")


@agent_app.callback()
def agent_root(ctx: typer.Context, root: RootOpt = None, as_json: JsonOpt = False):
    _group_globals(ctx, root, as_json)


@agent_app.command("list", help="every role, with its file and whether it exists")
def agent_list(ctx: typer.Context, root: RootOpt = None, as_json: JsonOpt = False):
    raise typer.Exit(cmd_agent(_ns(ctx, root, as_json, mode="list", role=None)))


@agent_app.command("info", help="print one role file, rendered")
def agent_info(
    ctx: typer.Context,
    role: Annotated[str, typer.Argument(help="one role, e.g. researcher")],
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    raise typer.Exit(cmd_agent(_ns(ctx, root, as_json, mode="info", role=role)))


@agent_app.command(
    "write",
    help="create missing role files (edited files are kept), or --refresh-clauses",
)
def agent_write(
    ctx: typer.Context,
    role: Annotated[
        str | None, typer.Argument(help="one role, or every missing starter role")
    ] = None,
    refresh_clauses: Annotated[
        bool,
        typer.Option(
            "--refresh-clauses",
            help="append only the clause lines the running scaffold added; project lines are kept",
        ),
    ] = False,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    raise typer.Exit(
        cmd_agent(
            _ns(
                ctx,
                root,
                as_json,
                mode="write",
                role=role,
                refresh_clauses=refresh_clauses,
            )
        )
    )


@agent_app.command(
    "status", help="per agent: open | done | blocked | failed | closed, plus its report"
)
def agent_status(ctx: typer.Context, root: RootOpt = None, as_json: JsonOpt = False):
    raise typer.Exit(cmd_agent_status(_ns(ctx, root, as_json)))


@agent_app.command(
    "done", help="record an agent's completion; refuses without a report"
)
def agent_done(
    ctx: typer.Context,
    name: Annotated[
        str, typer.Argument(help="the agent name, e.g. rh-<project>-RES-1")
    ],
    report: Annotated[
        str | None,
        typer.Option("--report", help="report path (default: .rh/reports/<name>.md)"),
    ] = None,
    outcome: Annotated[
        str,
        typer.Option(
            "--outcome",
            help="ok | blocked | failed | closed (closed = rule-13 close, no report needed)",
        ),
    ] = "ok",
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    _pick(outcome, agentstate_mod.OUTCOMES, "outcome")
    raise typer.Exit(
        cmd_agent_done(
            _ns(ctx, root, as_json, name=name, report=report, outcome=outcome)
        )
    )


@agent_app.command("send", help='steer one agent pane with "<one line>"')
def agent_send(
    ctx: typer.Context,
    name: Annotated[
        str, typer.Argument(help="the agent name, e.g. rh-<project>-RES-1")
    ],
    text: Annotated[
        list[str],
        typer.Argument(help='the one-line message, e.g. "focus on S07 first"'),
    ],
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    raise typer.Exit(
        cmd_agent_send(_ns(ctx, root, as_json, name=name, text=" ".join(text)))
    )


@agent_app.command(
    "wait", help="block until the named agent, or every open agent, reports"
)
def agent_wait(
    ctx: typer.Context,
    name: Annotated[
        str | None,
        typer.Option("--name", help="wait for one agent instead of all open"),
    ] = None,
    timeout: Annotated[
        int,
        typer.Option("--timeout", help="seconds before giving up (0 = no limit)"),
    ] = 900,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    raise typer.Exit(
        cmd_agent_wait(_ns(ctx, root, as_json, name=name, timeout=timeout))
    )


log_app = typer.Typer(
    help="`rh log tail [N]` — newest §7 event logs", no_args_is_help=False
)
app.add_typer(log_app, name="log")


@log_app.callback()
def log_root(ctx: typer.Context, root: RootOpt = None, as_json: JsonOpt = False):
    _group_globals(ctx, root, as_json)


@log_app.command("tail", help="read the newest event logs")
def log_tail(
    ctx: typer.Context,
    n: Annotated[int | None, typer.Argument(help="how many logs (default 20)")] = None,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    raise typer.Exit(cmd_log_tail(_ns(ctx, root, as_json, n=n)))


@app.command(
    "handoff",
    help="show (or --clear) the next-session handoff written by the Orchestrator",
)
def handoff(
    ctx: typer.Context,
    clear: Annotated[bool, typer.Option("--clear")] = False,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    raise typer.Exit(cmd_handoff(_ns(ctx, root, as_json, clear=clear)))


@app.command(
    "checklist", help="recompute .rh/CHECKLIST.md from disk (manual ticks kept)"
)
def checklist_cmd(ctx: typer.Context, root: RootOpt = None, as_json: JsonOpt = False):
    raise typer.Exit(cmd_checklist(_ns(ctx, root, as_json)))


@app.command(
    "preflight",
    help="reconcile phase, STATUS.md and the board before you ask the user anything",
)
def preflight(
    ctx: typer.Context,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    raise typer.Exit(cmd_preflight(_ns(ctx, root, as_json)))


@app.command(
    "verify",
    help="check every deliverable claim against the evidence it cites (rule 7)",
)
def verify(
    ctx: typer.Context,
    files: Annotated[
        list[str] | None,
        typer.Argument(
            help="optional source files/globs to verify instead of the configured deliverable "
            "(Typst #include targets are expanded automatically)"
        ),
    ] = None,
    strict: Annotated[
        bool,
        typer.Option(
            "--strict",
            help="also fail on claims with no evidence line (the phase-8 gate)",
        ),
    ] = False,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    raise typer.Exit(
        cmd_verify(_ns(ctx, root, as_json, strict=strict, files=files or []))
    )


@app.command(
    "data",
    help="every result's provenance: rh data add|check|drop|ls (--batch FILE imports many; --reattest keeps a changed script on record)",
)
def data(
    ctx: typer.Context,
    action: Annotated[str, typer.Argument(help="add|check|drop|ls")] = "ls",
    result: Annotated[
        str | None, typer.Argument(help="the result file, e.g. results/S07.csv")
    ] = None,
    batch: Annotated[
        str | None,
        typer.Option(
            "--batch",
            help="register every entry in a JSONL/JSON/CSV/TSV manifest (rh data add --batch FILE)",
        ),
    ] = None,
    script: Annotated[
        str | None, typer.Option("--script", help="the script that produced it")
    ] = None,
    source: Annotated[
        list[str] | None,
        typer.Option("--from", help="datasheet it read (csv/json); repeatable"),
    ] = None,
    note: Annotated[str | None, typer.Option("--note")] = None,
    task: Annotated[
        str | None, typer.Option("--task", help="board task id this result serves")
    ] = None,
    replaces: Annotated[
        str | None,
        typer.Option(
            "--replaces",
            help="older run this one replaces (archived + superseded with --reason)",
        ),
    ] = None,
    reattest: Annotated[
        bool,
        typer.Option(
            "--reattest",
            help="re-register the same result bytes after its script/datasheet changed (needs --reason)",
        ),
    ] = False,
    reason: Annotated[
        str,
        typer.Option(
            "--reason",
            help="why the replaced run is superseded, or what changed for --reattest",
        ),
    ] = "",
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    _pick(action, ("add", "check", "drop", "ls"), "action")
    raise typer.Exit(
        cmd_data(
            _ns(
                ctx,
                root,
                as_json,
                action=action,
                result=result,
                batch=batch,
                script=script,
                source=source,
                note=note,
                task=task,
                replaces=replaces or "",
                reason=reason,
                reattest=reattest,
            )
        )
    )


@app.command("side", help="side projects: rh side add|ls|show|set")
def side(
    ctx: typer.Context,
    action: Annotated[str, typer.Argument(help="add|ls|show|set")] = "ls",
    name: Annotated[str | None, typer.Argument(help="the side project")] = None,
    value: Annotated[
        str | None, typer.Argument(help="active|paused|done|dropped (for `set`)")
    ] = None,
    purpose: Annotated[str, typer.Option("--purpose")] = "",
    note: Annotated[str, typer.Option("--note")] = "",
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    _pick(action, ("add", "ls", "show", "set"), "action")
    if action == "set" and value is not None:
        _pick(value, tuple(sides_mod.SIDE_STATES), "state")
    raise typer.Exit(
        cmd_side(
            _ns(
                ctx,
                root,
                as_json,
                action=action,
                name=name,
                value=value,
                purpose=purpose,
                note=note,
            )
        )
    )


@app.command(
    "learn",
    help="global knowledge DB (mistakes/learnings/instructions/maps): rh learn topics|search|add|show|edit|retire|serve",
)
def learn(
    ctx: typer.Context,
    action: Annotated[
        str,
        typer.Argument(
            help="topics|search|add|mistakes|learnings|instructions|map|show|edit|retire|serve"
        ),
    ] = "topics",
    kind: Annotated[
        str | None,
        typer.Argument(
            help="mistake|learning|instruction|map (add/show/edit/retire), or step|vary for map"
        ),
    ] = None,
    target: Annotated[
        str | None,
        typer.Argument(help="title (add) | query (search) | id (show/edit/retire)"),
    ] = None,
    topic: Annotated[
        str,
        typer.Option(
            "--topic", help="domain slug, e.g. photonics; list with `rh learn topics`"
        ),
    ] = "",
    message: Annotated[
        str | None,
        typer.Option(
            "-m",
            "--message",
            help="the detail: what happened, the learning, or the instruction",
        ),
    ] = None,
    fix: Annotated[
        str, typer.Option("--fix", help="(mistakes) what to do instead")
    ] = "",
    new_title: Annotated[
        str | None, typer.Option("--title", help="(edit) replacement title")
    ] = None,
    tag: Annotated[
        list[str] | None,
        typer.Option("--tag", help="tag; repeatable (edit: replaces all tags)"),
    ] = None,
    origin: Annotated[
        str,
        typer.Option(
            "--from", help="who/where this was recorded (agent or project name)"
        ),
    ] = "",
    learning: Annotated[
        int | None, typer.Option("--learning", help="(mistake) link this learning id")
    ] = None,
    mistake: Annotated[
        int | None, typer.Option("--mistake", help="(learning) link this mistake id")
    ] = None,
    problem: Annotated[
        str, typer.Option("--problem", help="(map) the clean problem statement")
    ] = "",
    approach: Annotated[
        str,
        typer.Option("--approach", help="(map) short label for this way of solving it"),
    ] = "",
    step: Annotated[
        list[str] | None,
        typer.Option("--step", help="(map) one step; repeatable, in order"),
    ] = None,
    when: Annotated[
        list[str] | None,
        typer.Option("--when", help="(map) variation condition; pair with --then"),
    ] = None,
    then: Annotated[
        list[str] | None,
        typer.Option("--then", help="(map) variation path; pair with --when"),
    ] = None,
    reason: Annotated[
        str, typer.Option("--reason", help="(retire) why this no longer holds")
    ] = "",
    superseded_by: Annotated[
        str,
        typer.Option(
            "--superseded-by", help="(retire) replacement as kind:id, e.g. mistake:4"
        ),
    ] = "",
    kind_filter: Annotated[
        str, typer.Option("--kind", help="(search) restrict to one kind")
    ] = "",
    port: Annotated[
        int, typer.Option("--port", help="(serve) loopback port; 0 picks a free one")
    ] = 8765,
    host: Annotated[
        str, typer.Option("--host", help="(serve) bind address — loopback only")
    ] = "127.0.0.1",
    no_browser: Annotated[
        bool, typer.Option("--no-browser", help="(serve) do not open a browser")
    ] = False,
    retired: Annotated[
        bool, typer.Option("--retired", help="also list retired entries")
    ] = False,
    open_only: Annotated[
        bool,
        typer.Option("--open", help="(map list) only unsolved (no steps) problems"),
    ] = False,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    _pick(
        action,
        (
            "topics",
            "search",
            "add",
            "mistakes",
            "learnings",
            "instructions",
            "map",
            "show",
            "edit",
            "retire",
            "serve",
        ),
        "action",
    )
    if kind and action != "search":
        _pick(kind, (*knowledge_mod.KINDS, "step", "vary"), "kind")
    if kind_filter:
        _pick(kind_filter, knowledge_mod.KINDS, "kind")
    raise typer.Exit(
        cmd_learn(
            _ns(
                ctx,
                root,
                as_json,
                action=action,
                kind=kind,
                target=target,
                topic=topic,
                message=message,
                fix=fix,
                new_title=new_title,
                tag=tag or [],
                origin=origin,
                learning=learning,
                mistake=mistake,
                problem=problem,
                approach=approach,
                step=step or [],
                when=when or [],
                then=then or [],
                reason=reason,
                superseded_by=superseded_by,
                kind_filter=kind_filter,
                retired=retired,
                open_only=open_only,
                port=port,
                host=host,
                no_browser=no_browser,
            )
        )
    )


@app.command("taste", help="the user's coding taste DB: rh taste list|add|edit|delete")
def taste(
    ctx: typer.Context,
    action: Annotated[str, typer.Argument(help="list|add|edit|delete")] = "list",
    target: Annotated[
        str | None, typer.Argument(help="the one-line rule (add) | id (edit/delete)")
    ] = None,
    topic: Annotated[
        str,
        typer.Option(
            "--topic", help="domain slug, e.g. python|photonics; `list` filters by it"
        ),
    ] = "",
    rule: Annotated[
        str | None, typer.Option("--rule", help="(edit) replacement rule")
    ] = None,
    why: Annotated[
        str, typer.Option("--why", help="why the user wants it (a one-line rationale)")
    ] = "",
    tag: Annotated[
        list[str] | None,
        typer.Option("--tag", help="tag; repeatable (edit: replaces all tags)"),
    ] = None,
    origin: Annotated[
        str, typer.Option("--from", help="who/where this was recorded")
    ] = "",
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    _pick(action, ("list", "add", "edit", "delete"), "action")
    raise typer.Exit(
        cmd_taste(
            _ns(
                ctx,
                root,
                as_json,
                action=action,
                target=target,
                topic=topic,
                rule=rule,
                why=why,
                tag=tag or [],
                origin=origin,
            )
        )
    )


@app.command(
    "info", help="describe an artifact: what it is for, owner, sections, template"
)
def info(
    ctx: typer.Context,
    name: Annotated[
        str | None, typer.Argument(help="file name, e.g. PLAN.md | status")
    ] = None,
    template: Annotated[bool, typer.Option("--template")] = False,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    raise typer.Exit(cmd_info(_ns(ctx, root, as_json, name=name, template=template)))


skill_app = typer.Typer(help="install the bundled agent skill", no_args_is_help=False)
app.add_typer(skill_app, name="skill")


@skill_app.callback()
def skill_root(ctx: typer.Context, root: RootOpt = None, as_json: JsonOpt = False):
    _group_globals(ctx, root, as_json)


@skill_app.command("install", help="copy the bundled skill into a skills directory")
def skill_install(
    ctx: typer.Context,
    dest: Annotated[str | None, typer.Option("--dest")] = None,
    force: Annotated[bool, typer.Option("--force")] = False,
    root: RootOpt = None,
    as_json: JsonOpt = False,
):
    raise typer.Exit(cmd_skill_install(_ns(ctx, root, as_json, dest=dest, force=force)))


KNOWN_CMDS = {
    "init",
    "env",
    "add",
    "search",
    "tasks",
    "status",
    "workflow",
    "describe",
    "resume",
    "spawn",
    "info",
    "skill",
    "doctor",
    "agent",
    "log",
    "handoff",
    "checklist",
    "preflight",
    "verify",
    "data",
    "side",
    "learn",
}

# Short aliases, expanded only when no explicit subcommand is named.
ALIASES = {"-r": "resume", "--resume": "resume", "-t": "tasks"}


def _expand_alias(argv: list[str]) -> list[str]:
    if set(argv) & KNOWN_CMDS:
        return argv
    for short, cmd in ALIASES.items():
        if short in argv:
            return [cmd, *[a for a in argv if a != short]]
    return argv


def _print_help() -> None:
    app(args=["--help"], standalone_mode=False, prog_name="rh")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    argv = _expand_alias(argv)
    if not argv:
        _print_help()
        return 2
    try:
        return int(app(args=argv, standalone_mode=False, prog_name="rh") or 0)
    except typer.TyperException as exc:  # usage error: message + full help, exit 2
        ctx = getattr(exc, "ctx", None)
        message = exc.format_message() if hasattr(exc, "format_message") else str(exc)
        # a bad option value names the flag on stderr; an unknown command still
        # falls back to full help alone (the existing CLI contract)
        if getattr(exc, "param_hint", None):
            print(message, file=sys.stderr)
        if ctx is not None:
            print(ctx.get_help())
        else:
            if not getattr(exc, "param_hint", None):
                print(message, file=sys.stderr)
            _print_help()
        return 2
    except typer.Exit as exc:  # --help / --version / explicit exits
        return int(exc.exit_code)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
