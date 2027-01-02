# Roadmap

Shipped history. The live board is [ISSUES.md](ISSUES.md). Open boxes below are
stale (PyPI has been live since before v0.3.1). Do not add new work here.

`research-helper` is a terminal-first toolkit for running an AI-assisted research
project: a small CLI that owns state and gates, plus a skill that teaches an agent
to use it well. This file is the record of what shipped, not a promise.

---

## Vision

A research project should be reproducible from its files alone:

- every artifact is plain Markdown, every number has a generating script;
- every phase has a hard exit gate the CLI can check;
- an agent can resume from `STATUS.md` and `rh describe` without a transcript;
- the skill adds judgement, the CLI adds structure — neither reimplements the other.

---

## Principles

These hold for every item below. If a change would need an exception, it needs a
discussion first.

1. **No role info is hardcoded in `rh`.** Roles are `.rh/agents/<role>.md` files.
   `rh` only scaffolds an empty file on request; the Orchestrator fills it with
   the user. The launch command per role lives in `.rh/env.json`
   (`agents.commands.<role>`), and `{agent_file}` puts the role file into the
   harness's system-prompt area. **The harness flag itself is never hardcoded**
   (`--system-prompt-file`, `--append-system-prompt-file`, `--system-file`, …):
   the Orchestrator writes it in env.json for the harness in use. There is no
   `if harness == "pi"` branch anywhere in `rh`.
2. **Harness knowledge lives in data, never in Python.** `src/rh/harnesses.json`
   supplies the `rh init` start template (the user picks one), and
   `examples/envs/` carries the same snippets as copy-paste starting points the
   user edits. Python never learns a flag name.
3. **Placeholders are the only extension point.** New ways of passing a value to
   a harness (a list repeated as a flag, file contents inline, …) are new
   placeholders with a clear name, not special cases per harness.
4. **Checks are against disk, never self-reported.** `rh doctor` reads files and binaries and reports what is actually there;
   `rh tasks` / `rh status` print the phase-gate problems the same way.
   An agent saying "done" is not evidence.
5. **The Orchestrator does less, not more.** Every new command must remove a
   manual step the Orchestrator had to do by eye, or it does not ship.
6. **`rh` never calls an LLM, never downloads, never installs.** It displays,
   validates, mirrors, and opens what env.json names. Full stop.

---

## v0.1 — CLI core ✅

- [x] `.rh/` workspace, `.rh/env.json` as the single config source
- [x] `rh init`, `rh env show|set|list`, `rh describe`
- [x] heading-structured artifacts: `add note|literature|layout|gaps|problem|plan|status|manuscript`
- [x] task board: `add task` (with `--subtask`), `tasks`, `tasks set`
- [x] ~~`plan import`~~ removed: the plan is prose, the board is created explicitly
- [x] phase pipeline with gated `rh tasks phase` (no-arg shows the exit gate) and waivers
- [x] `rh status` — phase rail, progress bars, per-phase tasks
- [x] `rh search` — rg-first, Python fallback, no indexing
- [x] `rh workflow` — viewer for the agent-authored mermaid DAG (`bm`-first renderer priority + built-in text fallback)
- [x] `rh resume` — exec the configured agent in the current terminal with a go-forward prompt
- [x] rich-based UI (tables, bars, banners, phase rail); `--json` everywhere
- [x] environment is interviewed, never auto-probed (`rh env audit` removed)

## v0.2 — Distribution & skill 🚧

- [ ] publish `rh-cli` to PyPI (trusted publishing workflow)
- [ ] `uv tool install rh-cli` verified on a clean machine
- [x] bundle the skill in the wheel
- [x] `rh skill install` → `~/.agents/skills/research-helper/`
- [ ] add `rh skill install --dest ~/.pi/agent/skills/...` docs to the skill itself
- [x] README, ROADMAP, LICENSE, CI, publish workflow
- [x] pytest smoke tests in CI (3.11 / 3.12 / 3.13)
- [ ] tag v0.2.1 and cut the GitHub release (v0.1.0–v0.1.7 are tagged; 0.2.x carries the typer port, bounded `STATUS.md` and the board edits, and is not released)
- [ ] screenshot / asciinema of `rh status` and `rh tasks` in the README

## v0.2.1 — Board edits & upgrades ✅

The board could be created and advanced but not corrected, and a CLI upgrade had no
procedure. Both shipped in 0.2.1 (see `CHANGELOG.md`).

- [x] `rh tasks info <id>` — one task or subtask in full: fields, dependencies,
      subtasks, timestamps (`--json`)
- [x] `rh tasks rm <id> [--force]` — drop a task (with its subtasks) or one subtask;
      refuses `working` work and tasks others depend on unless `--force`; ids are
      never renumbered
- [x] `rh tasks reorder <id> (--before|--after) <id>` — move a task inside its phase;
      list order is display order
- [x] hand-editing `.rh/tasks.json` sanctioned for removal and reordering (SKILL.md §1),
      with the invariants written down
- [x] `.rh/ENVIRONMENT.md` records the `rh` version; the checklist flags a missing or
      stale record (`setup-rh-version`)
- [x] `rh init --force` keeps manual checklist ticks and recomputes generated ones;
      the upgrade procedure lives in SKILL.md §10

## v0.2.3 — Figures, provenance, side projects ✅

Shipped in 0.2.3 (see `CHANGELOG.md`).

- [x] `graphiker` role — figures, plots, 2-D fields, CAD/vector drawings, Mermaid
      flows and SVG illustrations, with the data→picture choice in the role file
- [x] typeset write-up — `project.manuscript` (markdown | typst | latex); the Writer
      follows the target venue/article type from `PROBLEM.md` / `OUTPUT_LAYOUT.md`
      and compiles the document; `rh verify` reads `MANUSCRIPT.md`, `.typ` or `.tex`
      and accepts `//`/`%` evidence comments
- [x] `rh data add|check|drop|ls` — every result registered with its script, datasheet(s)
      and a sha256 of each; the check fails on an unregistered or changed result, and
      on a script or datasheet edited after the result was produced
- [x] `rh data drop RESULT --reason` — retire a wrong result with no successor
- [x] provenance is enforced: `rh tasks`/`rh status`/`rh tasks phase` carry the
      `rh data check` warnings, and `rh verify` requires a cited result to be
      registered and current
- [x] `.rh/*.json` writes take one advisory lock, so parallel panes cannot lose a
      board or registry update (unix `flock`; Windows stays unlocked)
- [x] role files carry `contract: rh <version>`; `rh doctor` warns when one predates
      the running CLI instead of letting a stale system prompt run silently
- [x] `rh status` shows side-project progress, and `rh side` flags an active side
      with no tasks or a finished one with work still open
- [x] `rh data add --replaces OLD --reason WHY` — a new run archives the old file to
      `.rh/.bak/`, removes it from `results/`, and keeps the superseded record
- [x] side projects (`rh side`, `rh add task --side`) — tracked beside the main board
      without moving its progress, gates or preflight; no extra agent allocated
- [x] `rh tasks` indents each subtask under its task
- [x] starter agent files (`.rh/agents/<role>.md`, wired in as the system prompt with
      `{agent_file}` / `--append-system-prompt`) carry the new work: the Orchestrator
      opens the Graphiker, gates on `rh data check` and tracks side projects; the
      Researcher registers each result, Reviewer and Critique demand its script and
      datasheet, the Writer may not cite a result that fails the check

## v0.2.4 — Done reaches the Orchestrator, drawio workflows ✅

Shipped in 0.2.4 (see `CHANGELOG.md`). Both items came from `ISSUES.md`: a finished
agent that only the user noticed, and a workflow diagram nobody could edit.

- [x] `rh resume` records the backend pane (`.rh/orchestrator.json`), and
      `rh agent done` pushes one line into it through the backend's primitive:
      `tmux send-keys`, `tuios send-agent-message`, `herdr agent prompt`
- [x] `agents.notify` overrides the push command; the state file remains the signal
      of record, a shell in a tmux pane is refused, and a failed push never fails
      the close
- [x] `.rh/workflow.drawio` is the preferred diagram source and `rh workflow`
      exports `.rh/workflow.png` with the drawio CLI; `.rh/workflow.mmd` stays the
      fallback (and keeps the ASCII view)
- [x] role files and the checklist choose drawio first when `rh workflow --tools`
      shows it, so the Graphiker uses the drawio-design skill instead of guessing

## v0.2.5 — A pass covers bytes ✅

Shipped in 0.2.5 (see `CHANGELOG.md`). Ported from the `academic-pipeline` skill's
integrity and two-stage-review protocols — the ideas, not the state machinery.

- [x] `rh verify` records the digest it checked (`.rh/verify.json`); a clean run is
      the only thing that records, and an edit makes the pass stale
- [x] `rh status` / `rh tasks` report a stale pass, and `rh tasks phase 9` refuses a
      missing or stale one (the phase-8 gate now means the current bytes)
- [x] skill rules 17–19: retrieved text is data not instructions, a pass describes
      bytes, every check declares blocking or advisory
- [x] skill: mid-entry table, the three gates that are never slimmed, numbered
      critique concerns closed by id, the seven AI failure modes, a narrower
      re-critique after a revision, denominators in the write-up, counted loop caps
- [x] `tests/test_skill_contract.py`: the pass lifecycle, the phase-8 gate, a full
      phases 0–9 walk, and the skill-vs-CLI command check (the v1.0 fixture below)

Left out on purpose: the pipeline's Material Passport, `ARS_*` flags, model tiering
and five-agent topology — `.rh/` plus `rh preflight` already is this project's
state — and splitting `SKILL.md` into `references/`, which needs `rh skill install`
to copy a tree first.

## v0.2.6 — An address the backend can reach, and names a person can say ✅

Shipped in 0.2.6 (see `CHANGELOG.md`). Both items came from `ISSUES.md` and GAPS
C6 in `oam_scg`: a completion push that could not find its pane in tuios, and
`rh-<project>-<role>` names nobody wanted to type.

- [x] `rh resume` records the **configured** backend's addressable id; a tuios
      pane is the short id its commands accept, even when `HERDR_PANE_ID` is also
      set by the host
- [x] the push line is one sentence (`RES-1 has completed its work.`); blocked
      and failed outcomes still say so, the report stays in `rh agent status`
- [x] agent names are role tags (`RES-1`, `REV-1`, `LIT-1`, …), numbered per
      role and continued from legacy `rh-<project>-<role>` files
- [x] agent lookup is case-insensitive; brief, report and state paths keep the
      tag's case so the file named in the prompt is the file `rh agent done` reads

## v0.2.7 — Names stay unique, the skill stays lean, upgrades stay safe ✅

The four items in `ISSUES.md`, checked against the CLI rather than a changelog:

- [x] agent names keep the project prefix and change only the agent part:
      `rh-<project>-RES-1`, `rh-<project>-REV-2` …; the 0.2.6 short `RES-1` files
      and the older `rh-<project>-<role>` files both continue the numbering
- [x] Pi's shipped template no longer passes a bare skill name to `--skill`
      (Pi reads it as a path relative to the project root, which produced
      `skill path does not exist`); skills come from Pi's own discovery, and
      `rh doctor` warns about an old template
- [x] `rh init --force` is a real upgrade: it adds new config keys, refreshes
      generated role files nobody edited and shipped launch commands that still
      match an old template, archives before writing, and keeps tailored files,
      notes, logs, tasks and results; a tailored Graphiker gains the chart block
- [x] the Graphiker's workflow chart is a reader-facing diagram: plain-language
      node labels, phase lanes, conditional arrows, the current step and a
      written legend, with task ids only as secondary tags
- [x] `SKILL.md` is ~22% smaller by bytes and ~55% fewer lines, with every rule,
      phase gate, artifact contract and command row intact

## v0.3 — Orchestration

The CLI now both prepares and opens the harness: `rh resume` runs the Orchestrator
with the model/thinking/skills from env.json, and `rh spawn <role>` opens any other
role agent with the command written there.

- [x] `rh spawn <role>` — pane via `agents.spawn`, or a detached process with a log
      in `.rh/logs/`; session facts (model, skills, board tasks) appended to the prompt
- [x] `rh info <FILE.md>` — purpose / owner / phase / sections / template per artifact
- [x] `rh resume` honours `agents.roles.orchestrator` (model + thinking) and
      `agents.commands.orchestrator`, loading only `agents.skills`
- [x] `examples/` — starter spawn and configuration scripts
- [x] `rh spawn terminal <cmd>` — shell terminal in a new pane (`agents.shell`, `agents.split`)
- [x] `.rh/agents/<role>.md` per-role files + `rh agent list|info|write` (no role
      info hardcoded; `{agent_file}` wires the role file into the CLI system-prompt flag)

### Sidequest tracking (next version)

A tangent is real work, so it goes on the board instead of living in the chat:
whoever notices it records it, timeboxes it, and brings it back to the user.
(A *side project* — a talk deck, a demo — shipped in 0.2.3 as `rh side`, outside the
main board. A sidequest is different: it branches from a main step and must not
silently become the main line.)

- [ ] `rh add task --kind sidequest "..."` — a sidequest carries the step it branched
      from, why it came up, a timebox, and its own state; it shows on `rh tasks` under
      that step, so "what are we actually doing" stays honest while the plan waits
- [ ] closing one records an outcome — `kept` (fed back into the step), `dropped`
      (with the one-line reason) or `promoted` (becomes a `PLAN.md` step via
      `rh add task`), plus where its result landed (`results/`, `LITERATURE.md`) —
      so a sidequest never silently becomes the main line or disappears
- [ ] `rh status` counts open sidequests next to the working tasks and flags one that
      blew its timebox; `rh tasks -k sidequest` (or `--kind`) filters them
- [ ] `SKILL.md` rule: do not chase a tangent mid-step — record it, timebox it, ask
      the user, then promote or drop it (rule 11 waivers stay separate)

No new command namespace: sidequests ride the board, the task states and the phase
gates, so `rh tasks` remains the one place work is visible.

## v0.4 — Make the Orchestrator do less

Every item here removes a manual Orchestrator step. Ordered roughly by value.

- [x] `rh doctor` — one command that checks what the Orchestrator currently has
      to eyeball: `agents.shell` exists, `agents.split` valid, every
      `agents.commands.*` has `{agent_file}` (+ `{prompt}`/`{prompt_file}`),
      role file exists for every role with a command, `agents.spawn` template is
      shell-splittable. Checks by name, never probes _what_ to use.
- [x] `examples/envs/pi.sh`, `examples/envs/claude.sh`, `examples/envs/codex.sh` —
      copy-paste ENV snippets per harness (the only place harness flags live).
- [x] Placeholder list-expansion — `{skills}` today expands to one token
      (`research-helper,crw`); harnesses usually want `--skill a --skill b`. Add
      syntax-or-placeholder for repeated expansion, and `{agent_file_contents}` for
      harnesses that want the file inline rather than by path.
- [x] Validate `agents.commands.*` templates at `rh env set` time (warn there,
      not only at spawn time): missing `{agent_file}`, missing `{prompt}`/
      `{prompt_file}`, unsplittable template.
- [x] `rh handoff` — rule 14 as a file: `STATUS.md` + `PLAN.md` + checklist +
      env tail in one pack a fresh session can read without a transcript.
- [x] Interactive terminal pane for `rh spawn terminal` — opens a live shell in
      the pane and runs the command in it (`exec` shell after the command), instead
      of one-shot `fish -c '<cmd>'` which exits immediately; covered by
      `tests/test_issues_034.py` (`terminal_plan` keeps the shell usable).
- [x] Checklist v2 (content, not just existence): `STATUS.md` has the
      `phase: | step: | updated:` header, every `PLAN.md` step has a `verify:`
      command, every `LITERATURE.md` entry has a DOI, `OUTPUT_LAYOUT.md` has
      exactly one layout.
- [x] `rh agent status` — who is running, on which model, in which pane
      (reads `.rh/logs/` spawn records).
- [x] ~~`rh gate check`~~ folded into `rh tasks` / `rh status` (warnings + the `gate` object in `--json`) in 0.2.
- [x] `rh log tail` — read the §7 event log without opening files.
- [x] Concurrent budget enforcement from `agents.count` — track spawns in
      `.rh/logs/`; refuse the (count+1)th concurrent agent without `--force`.

## v0.6 — Completion contract & reconciliation ✅

Every item here came from `ISSUES.md`: an Orchestrator that could not tell a
finished agent from a thinking one, a resumed session with three disagreeing
descriptions of the state, and two rules that were virtues instead of commands.

- [x] `rh spawn` writes `.rh/briefs/<agent-name>.md` and launches with one line
      naming it, so a long prompt is never pasted by hand and submission is the
      harness's job
- [x] agent names are mechanically unique (`-2`, `-3` … on collision), and one
      `{agent_name}` keys the brief, the report, the state file and the pane
- [x] `rh agent done <name>` records completion only with a non-empty report;
      `--outcome closed` is the rule-13 close
- [x] `rh agent status` / `rh agent wait` read the state file — `open | done |
      blocked | failed | closed` plus the report path — never a screen
- [x] `agents.count` counts pane spawns, because open state files are the count
- [x] role files carry the completion clause; `rh doctor` warns (without failing)
      when a tailored file lacks it
- [x] `rh preflight` reconciles board phase, `STATUS.md` header and artifacts,
      applies artifacts > `STATUS.md` > board and logs, and never writes
- [x] SKILL.md rule 9 states the precedence and makes a stale status file a
      defect fixed at session start; phase 5 opens with `rh preflight`
- [x] `rh verify [--strict]` pairs each manuscript claim with its `evidence:`
      files and checks its numbers against them; the phase-8 gate names it
- [x] `project.inputs` records confirmed vs assumed values (who/when for
      confirmed); `rh env show` marks assumed ones, `rh status` warns, rule 16
      keeps an assumed value out of a claim

Still open from the same session:

- [x] `rh agent send <name> "<one line>"` behind an `agents.send` template, so the
      Orchestrator stops hand-typing `send-keys` (and cannot forget the `Enter`)
- [x] `rh resume` surfaces done-but-unread reports in its first prompt, not only
      through `rh preflight` and `rh agent status`

## v0.5 — Custom agents

A role in `rh` is a file (`.rh/agents/<role>.md`) plus a launch command
(`agents.commands.<role>`) and optionally a model (`agents.roles.<role>`).
Today all three must be set one at a time, and only the starter roles are
scaffolded by `rh agent write`.

- [ ] `rh agent new <role>` — create a custom role in one step: ask for the
      one-line purpose, scaffold `.rh/agents/<role>.md` with it, then record
      `agents.commands.<role>` (copy `agents.commands.default`, or ask for the
      flags with the user) and `agents.roles.<role>.model` in `.rh/env.json`. Refuse
      to overwrite an existing role file without `--force` (archive first).
- [ ] `rh agent edit <role>` — open the role file, and show which ENV keys
      belong to that role (command, model, thinking) so they are edited together.
- [ ] `rh agent rm <role>` — archive the role file to `.rh/.bak/` and remove
      `agents.commands.<role>` / `agents.roles.<role>`, refusing while that role
      still owns open tasks.
- [ ] `rh agent write` scaffolds every role that has a command or a model in
      env.json, not only the starter six (custom roles included).
- [ ] `rh doctor` checks custom roles the same way as starter roles: file
      present, command splittable, `{agent_file}` + `{prompt}` wired, model set —
      and names any role that appears in one place but not the others.
- [ ] `rh describe --json` lists each role with its file path, model and
      command source, so an Orchestrator can see the roster without reading env.json.

## v0.5 — UX & retrieval

- [ ] `rh status --watch` — live refresh while an agent works
- [ ] `rh search --context N` — show surrounding lines / section anchors
- [ ] `rh tasks --edit` — move a task between lanes interactively
      (non-interactive ordering already ships as `rh tasks reorder`)
- [ ] `rh add literature` resolves DOI metadata when a resolver is configured
- [ ] shell completions (`rh completion bash|zsh|fish`)
- [ ] docs site with the skill rendered as a readable guide

## v1.0 — Stable

- [ ] freeze the `--json` schema for `describe`, `status`, `tasks`, `env show`
- [ ] deprecation policy for config keys and artifacts
- [x] end-to-end fixture: a toy project that runs phases 0–9 in CI
      (`tests/test_skill_contract.py`)
- [ ] plugin hook for custom phases / roles
- [ ] drop the hardcoded role/phase lists that still live in `tasks.PHASES`,
      `PHASE_EXIT`, `cli.REQUIRED_BEFORE`, `artifacts.ARTIFACTS`, and
      `config.ENV_SCHEMA` `agents.roles.*` entries — phases and roles become
      data files (`.rh/phases.md`, `.rh/agents/`), validated the same way env.json is

---

## Non-goals (explicit)

- A web UI or a hosted service.
- A model gateway — `rh` never calls an LLM.
- A reference manager — it delegates to `zot`, `bibtex`, or the user.
- Replacing the agent. The skill is instructions, not an agent runtime.
- **A harness registry / adapter layer.** `rh` does not learn flag names per
  harness. `examples/envs/` / `harnesses.json` + placeholders are the whole integration
  surface. If a harness needs a flag `rh` cannot express as a placeholder, the
  answer is a new placeholder, not a harness branch.
- **Auto-probing the machine** ("which harness is installed, which shell, which
  shell layout"). `rh doctor` verifies _named_ things exist; it never decides
  what the user should use. A binary on PATH is not a project decision.

---

## How to help

Open an issue with the phase and command you were using, the exact output, and
what you expected. Small, focused PRs are easier to review than rewrites; tests
live in `tests/` and run with `uv sync --extra dev` then `uv run pytest -q` (plus
`uv run pyflakes src/rh tests` — the same gate CI runs).
