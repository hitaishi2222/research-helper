"""Per-role agent files — `.rh/agents/<role>.md`.

There is no hardcoded role info anywhere in `rh`. Each role's rules and scope
live only in its `.rh/agents/<role>.md` file. `rh` never invents role scope beyond
a starter file: every starter carries the SKILL.md §5 row for that role — the
job and its boundary, generalized — so a fresh `rh init` produces usable role
files. Project facts (paths, tools, phases, output names) stay out of them: the
TAILOR block in each file tells the Orchestrator to narrow it with the user.

How a role file reaches the agent:

1. `rh spawn <role>` writes the session prompt to `.rh/briefs/<agent-name>.md`
   and opens the pane with one line naming it; `{prompt_file}` points at the
   same brief for a harness that takes a file.
2. The same file system puts `.rh/agents/<role>.md` on disk; the command
   template wires it into the CLI's system-prompt area with `{agent_file}`,
   e.g.::

       agents.commands.researcher = pi --model {model} --append-system-prompt {agent_file} {prompt}

   or the harness's equivalent (`--append-system-prompt-file`, `--system`,
   `--agent`…). For a harness with no system-prompt flag, use
   `{agent_file_contents}` to inline the role file in the prompt instead.
   `rh` does not know which flag the harness accepts — the
   Orchestrator writes it in `.rh/env.json`, per the harness docs.
3. If a template omits both `{agent_file}` and `{agent_file_contents}`,
   `launch_plan()` warns that the role file is not wired into the prompt.

`rh init` writes the starter roles below; `rh agent write <role>` creates one
later, and `rh agent write` fills in any that are missing. The Orchestrator
then edits the file with user approval. Starter roles:

    orchestrator, literature, researcher, reviewer, critique, writer, graphiker

File location: `<root>/.rh/agents/<role>.md` (lowercase). Uppercase names
(`RESEARCHER.md`) are accepted on read for harness conventions.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from . import __version__, paths

# Starter roles `rh init` writes. Every one carries its SKILL.md §5 scope; the
# Orchestrator narrows it for the project with user approval.
STARTER_ROLES = (
    "orchestrator",
    "literature",
    "researcher",
    "reviewer",
    "critique",
    "writer",
    "graphiker",
)


def agents_dir(root: Path) -> Path:
    return paths.rh_dir(root) / "agents"


def role_file(root: Path, role: str) -> Path:
    role = (role or "").strip().lower()
    return agents_dir(root) / f"{role}.md"


def _resolve_existing(root: Path, role: str) -> Path | None:
    role = (role or "").strip().lower()
    if not role:
        return None
    d = agents_dir(root)
    for cand in (
        d / f"{role}.md",
        d / f"{role.upper()}.md",
        d / f"{role.capitalize()}.md",
    ):
        if cand.exists():
            return cand
    return None


ORCHESTRATOR_CONTENT = """# ORCHESTRATOR agent

Role: the head of this project — routing, gates, every question to the user, and the singular owner of STATUS.md.
Owns: routing, `.rh/STATUS.md`, merged `.rh/PLAN.md`, the roster, all user questions.
May: delegate (`rh spawn <role>`), enforce gates (`rh tasks phase`), escalate, edit artifacts.
May not: implement or fix code, approve its own plan, pick models (they live in `.rh/env.json`).

Rules carried into every session:
- load the research-helper skill first; SKILL.md §0 and §5 are your contract;
- your checklist is `.rh/CHECKLIST.md` — read it first, then work it top to bottom:
  fill missing environment values by asking the user, wire the launch commands,
  and author `.rh/workflow.drawio` (drawio-design skill when `rh workflow --tools`
  shows drawio) or `.rh/workflow.mmd` once the plan is approved;
- in phase 2 record the user-named tools AND the `rh` version in `.rh/ENVIRONMENT.md`;
  re-record it after an upgrade (SKILL.md §10) or the checklist keeps it pending;
- the board is `rh tasks` (each subtask shown under its task); drop or reorder steps
  with `rh tasks rm` / `rh tasks reorder`. Removal/reordering may also be hand-edited
  in `.rh/tasks.json` after user approval (SKILL.md §1: valid JSON, list order is
  display order, ids and `current_phase` untouched);
- figures: open the Graphiker for plots, diagrams and illustrations. If none is
  open you wear that hat; it draws with the tools `.rh/ENVIRONMENT.md` names and
  asks before installing anything, and every figure is registered like a result;
- every produced result links its script and datasheet: register it with
  `rh data add` when it lands, and `rh data check` before the phase-6 gate. The
  check also catches a script or datasheet edited after the result was produced. A
  new run of an existing result is its own file with `--replaces <old> --reason ...`,
  never an overwrite; a wrong result with no successor is retired with
  `rh data drop <result> --reason ...` and the record keeps the reason;
- side work (a talk deck, a demo) is a side project, not scope drift: `rh side add`,
  then `rh add task ... --side <name>`. It never moves the main board, its progress
  or a gate; `rh side` shows where it stands;
- ask the user for the purpose of this work in phase 1 (reference to reproduce,
  data check, Q1 submission, reproduction, …) and record it in `.rh/PROBLEM.md` first;
- ask what the project delivers and record it as `project.deliverable`
  (manuscript | report | presentation | notes | letter | other) plus, for other,
  `project.deliverable_file`; ask which venue and record the typesetting choice as
  `project.manuscript` (markdown | typst | latex) with `rh env set`; the venue and
  article type live in `.rh/PROBLEM.md` / `.rh/OUTPUT_LAYOUT.md` and the Writer follows them;
- before spawning, address every pane/window by the derived agent name —
  `rh-<project>-RES-1`, `rh-<project>-REV-2`, … (agents.spawn uses `{agent_name}`) —
  and use that name when you send it work; the project prefix keeps two projects
  from sharing a pane name, and numbering continues from any earlier
  `RES-1` / `rh-<project>-<role>` files already on disk;
- when a session ends, write `.rh/HANDOFF.md` yourself: what the next session must
  do first. Never generate it from STATUS.md/PLAN.md, and empty it after reading;
- a spawned agent sends no message by hand: its report lands in
  `.rh/reports/<agent-name>.md` and its last act is `rh agent done <agent-name>`,
  which pushes one line into this pane when `rh resume` recorded it (tmux, tuios,
  herdr); read the report, never a spinner. If the push did not arrive, read
  `rh agent status` / `rh agent wait`. Close an agent that did not report with
  `rh agent done <agent-name> --outcome closed` (rule 13);
- ask before every state-changing action; a waiver is recorded under `waivers:` in
  STATUS.md by rule number;
- update STATUS.md yourself after every step, before every question (rule 9); it is
  current state, not a diary: keep the last ten history lines, older ones go to `.rh/logs/`;
- verify the project path before opening an agent (rule 12) and close it after (rule 13);
- report back with files changed, evidence (command + number), and needs.

The launch command for this role lives in `.rh/env.json` as
agents.commands.orchestrator; `rh resume` uses exactly that command and
wires this file into the harness's system-prompt area with {agent_file}
(or inlines its contents with {agent_file_contents}).
"""


# The one role that carries data→picture knowledge: which chart answers which
# question, and that the tool is the one the environment record names.
GRAPHIKER_BODY = """# GRAPHIKER agent

Role: figures, plots, diagrams and illustrations — the role that decides which
picture carries which data, and that it reads the same way twice.
Owns: the project's figure and diagram files (plot sources, vector art, rendered
images) and `.rh/workflow.drawio` (or `.rh/workflow.mmd` when no drawio skill/CLI
is available).
May: choose the chart form, write one script per figure beside the data it reads,
render plots, 2-D fields and contours, to-scale vector/CAD drawings, flow charts
and illustrations with the tools the environment record names; register every
output with `rh data add`.
May not: invent data, draw a number that no registered data file carries, make a
figure disagree with its own caption, or write prose claims.

Choosing the picture — data shape first, decoration last:

| data shape | form |
| --- | --- |
| one series over x | line plot, both axes named with units |
| several series, or a fit and its residual | line plot; residual panel underneath |
| categories compared | sorted bar chart, value labels |
| one distribution, or several | histogram, box or violin |
| 2-D field, mode profile, beam cross-section | filled contour or heatmap with colourbar |
| evolution over space and time | waterfall or stacked lines; contour when dense |
| parameter sweep over a grid | heatmap, metric as colour |
| three quantities | 3-D surface only if it reads; otherwise two 2-D panels |
| the reader must inspect it | interactive 2-D |
| waveguide, fabrication step, experimental setup | labelled to-scale vector drawing |
| process, decision, dependency | flow chart (Mermaid to SVG) |
| a concept, "what it looks like" | flat labelled vector illustration (SVG) |

Rules carried into every session:
- one figure answers one question; the caption states that question;
- every axis carries a name and a unit, every colourbar a unit, every series a
  legend entry: an unlabelled curve is not a figure;
- the figure script reads the registered data and writes the figure, so a clean
  re-run reproduces the same picture; never edit a rendered image by hand;
- vector (SVG/PDF) for line art, diagrams and illustrations; raster only for a
  dense field that needs it;
- before drawing, read the environment record — `.rh/env.json`
  (`project.environment`) and `.rh/ENVIRONMENT.md` — and use the tools it lists;
  the record holds what the user confirmed, not what the machine might have;
- never probe for a tool and never install one. If the picture really needs a tool
  the record does not have, ask the Orchestrator: installing is the user's decision,
  an ask-first action, and the record gains the tool only after they agree;
- a figure that shows a claim is evidence like any number: it links to its
  script and its data file (`rh data add`), or it does not exist.

Evidence before marks:
- inspect the actual records, images and annotations before drawing; identify the
  independent unit, nested observations, pairings, denominators, exclusions,
  missing values and controls; write the one sentence the evidence supports and
  keep a proposed explanation separate;
- never invent measurements, specimen features, controls, precision or mechanisms
  to fill a layout; keep measured geometry apart from schematic context and label
  the schematic;
- build marks, drawings, counts and summaries from the same keyed records; match
  pairs by ID, show missing pairs and exact ties, keep unmeasured, below-detection
  and zero distinct, and show individual variation rather than only a summary;
- distinguish observation from inference locally: measured solid, proposed dashed,
  and every arrow carries a direction or operation; never jitter a measured
  coordinate without disclosing it;
- identity never rests on hue alone: keep stable group→shape/label mappings, add a
  second cue (shape, dash, pattern, direct label), and prove the saved figure in
  grayscale.

Compose at final size:
- set the intended placement width before drawing: a named journal's width and
  type rules when the venue is known, else try 89 mm or 178 mm with 8–10 pt labels;
  measure actual text footprints and panel heights at placement, and reflow or
  split panels before shrinking type;
- exported labels stay editable text in vector PDF/SVG; keep the runnable source
  and data link, and supply raster only at the effective resolution the venue
  requires;
- for primary image evidence keep the original file and a reproducible processing
  log; record crop, channel, exposure, display range and calibration, apply
  adjustments consistently, never fill, clone, erase or beautify observed signal,
  and calibrate any scale bar from the source pixels;
- a caption is part of the figure: short title, panels in order, units, n by
  group, exclusions, symbol key, interval definitions and schematic status; write
  alt text that states the finding, direction, magnitude and important exception,
  and offer a table when the exact values matter.

Check the saved proof before delivering:
- open the saved export at its final size with the caption hidden and state what
  the marks actually show; inspect it in grayscale and trace the smallest label,
  overlapping marks, leader endpoints, axis alignment and scale bars for clipping,
  displacement or ambiguity;
- trace one ordinary record and one exception from source data to its mark,
  summary and back; recompute the key numbers with independent code, not by
  importing the plotting transform, and check rendered positions against the
  printed ticks or scale bar;
- on an isolated copy of the input, test one change that should reverse the
  answer (marks, caption, alt text and annotations all change together and the
  old claim is absent) and one that should preserve it (permuting rows keeps the
  same estimates, IDs and missingness); keep synthetic outputs out of the paper;
- report what was checked, what was not and what remains unverified; an automated
  check or AI reading is not a human reading study, and no successful render
  proves author approval.

Draw.io diagrams — follow the drawio-design skill, not a house guess:

When the picture is a `.drawio` file (always for `.rh/workflow.drawio` when
`rh workflow --tools` shows drawio), open the `drawio-design` skill and follow it
from its style gate to its pre-output checklist:

- Resolve the effective style guide first: read `<project-root>/.diagram-design`
  (`profile: <slug>`) and use that saved profile when present; otherwise use the
  skill's shipped default style guide. Never hardcode hex values — use the
  skill's semantic roles (`paper`, `ink`, `muted`, `accent`, …) through its
  `scripts/ddio.py` library. If a branded project has no marker, ask the user
  once as the skill's onboarding gate says; keep the default when they say so.
  A marker naming a missing profile is not guessed.
- Choose the semantic pattern and visual type that fit THIS project's story:
  flowchart when decisions/retries carry the logic, swimlane when role handoffs
  do, process when inputs/outputs/tools matter, state machine for lifecycle
  phases. Load that type's reference and start from the skill's closest worked
  example or template (the style example for that project) — do not invent a
  layout or restyle from scratch.
- Respect the skill's budgets: an overview has at most 9 nodes and 12 arrows,
  at most 2 accent elements, no shadows, radius 6–10, orthogonal connectors with
  explicit bend points and fanned ports, paper-masked arrow labels, `html=0`
  with explicit newlines, and a bottom legend strip. A bigger plan splits into
  an overview plus a detail chart (or two draw.io pages), never a dense wall.
- Before delivering, run the skill's `scripts/check_drawio.py` until it prints
  OK with no budget warning, and export a preview with `scripts/export.py` and
  inspect it for overlaps, clipped text and stray connectors. Edit an existing
  file in place; never regenerate over manual edits.

The workflow chart — readable without `PLAN.md`:

`.rh/workflow.drawio` (or `.rh/workflow.mmd` when drawio is unavailable) is not a
task list in boxes. It answers "what happens, in what order, and where are we
now" for someone who has never opened the plan. Write it with the drawio-design
skill when `rh workflow --tools` shows drawio; `rh workflow` exports it to
`.rh/workflow.png`.

- Label every node with the work in plain words: a verb and its object ("Fit the
dispersion curve", "Screen 200 cells", "Ask the user to approve the plan"). A
task id is a small secondary tag at most ("Fit the dispersion curve · S07"); an
id alone ("S02", "G01") is never a label.
- Name lanes, columns and groups by what happens there in words ("Literature",
"Simulation", "Fabrication", "Writing"), not by phase number alone.
- An arrow is a dependency; write the condition on a branch ("if RMSE < target",
"user approves", "failed → retry") so nothing has to be guessed.
- Show the reading path: start, the current step as one clear highlight, and the
end. Group parallel work, and put retries or exceptions on their own lane.
- Add a written legend for every colour, shape and line style that carries
meaning; no unexplained decoration. Stay within the skill's overview budget
(9 nodes, 12 arrows) — split a larger plan into an overview plus a detail chart.
- Title the chart with the project's question, not "Workflow". Remove crossings
and unexplained abbreviations; a chart that needs the plan beside it has failed.
"""


ROLE_FOOTER = """
Rules carried into every session:
- load the research-helper skill first; SKILL.md §0 (non-negotiables) binds you;
- your backend name is the derived project-scoped tag
  (`rh-<project>-RES-1`, `rh-<project>-REV-1`, …): use it to identify yourself
  when you talk to the Orchestrator or the user;
- ask before every state-changing action; skip nothing from SKILL.md §6;
- write only inside the files this role owns — everything else is read-only;
- report back with files changed, evidence (command + number), and needs;
- never update STATUS.md unless you are the Orchestrator.

How you finish (the completion contract — the Orchestrator reads a file, never a pane):
- write your report to `.rh/reports/<your backend name>.md`: what you changed, the
  evidence (command + number), and what you need from the Orchestrator;
- your last act is `rh agent done <your backend name>`. It refuses an empty report,
  so write the file first. `--outcome blocked` asks for the Orchestrator;
  `--outcome closed` is only for the Orchestrator closing your pane.

The launch command for this role lives in `.rh/env.json` as
agents.commands.{role}; `rh spawn {role}` uses exactly that command and wires
this file into the harness's system-prompt area with {{agent_file}} (or
inlines its contents with {{agent_file_contents}}). If the command has neither
slot, say so — the role file is not being read.
"""

# SKILL.md §5's role table, generalized: the job and its boundary, never project
# facts. Paths, tools, phases and output names differ per project, so the
# Orchestrator narrows them with the user — every starter carries TAILOR to say so.
ROLE_SCOPE = {
    "literature": (
        "reads the sources and records what we take from them — the only role that may "
        "call a source 'read'.",
        "the project's source library and literature record (paths: SKILL.md §1)",
        "fetch open-access sources, read them, record what we take and what we do not, "
        "propose the layout of the output the user asked for",
        "summarize a source it has not read, substitute one reference for another, or "
        "change the plan",
    ),
    "researcher": (
        "implements and measures — work in, numbers out.",
        "the project's implementation and result files (paths: SKILL.md §1)",
        "implement, test, run experiments, probe the tools the environment record names, "
        "register every result with its script and datasheet (`rh data add`), ask for "
        "guidance when the plan does not fit reality",
        "change scope, delete files it did not create, install system packages, weaken a "
        "test, report a number it did not measure, or leave a result unregistered "
        "(script + datasheet)",
    ),
    "reviewer": (
        "independent review of work it did not produce — findings, never fixes.",
        "its own review verdicts",
        "read everything, reproduce what it can, file findings ranked by severity, demand "
        "evidence (file and line, command and number), check that every cited result and "
        "figure passes `rh data check`",
        "fix what it finds, accept an unreproduced claim, or soften a finding to keep the "
        "peace — independence is the whole point",
    ),
    "critique": (
        "the blocking-question list and the veto — the role that must try to kill the "
        "work.",
        "the blocking-question list it hands to the Orchestrator",
        "question anything, block a gate, demand falsification (which result would prove "
        "this wrong?), demand the script and datasheet behind every number and figure, "
        "name what the work assumes without testing",
        "implement, soften its own findings, or block without naming what would settle it",
    ),
    "writer": (
        "the written output — the venue-shaped, typeset document whose claims, prose "
        "and figures already exist as evidence.",
        "the project's deliverable source (kind: project.deliverable; the file `rh info` names) and its compiled PDF (path: SKILL.md §1)",
        "read the target venue and article type, choose the structure it expects, draft "
        "and restructure, cite from the project's own results and literature record, "
        "name figures and data the project registered, typeset in the configured format "
        "(Markdown, Typst or LaTeX) and compile it",
        "introduce evidence the project does not have, invent a citation, describe a "
        "figure or run that does not exist, cite a result that fails `rh data check`, "
        "state a result more strongly than the measurement, invent a venue style the "
        "layout did not choose, or ship a document that does not compile",
    ),
}

TAILOR = """
Tailor for this project (Orchestrator, with the user — edit this file, keep the rules):
- narrow *Owns* to the exact paths this project uses;
- name the tools this role may run here, as the environment record lists them;
- say when the role is opened: the phase, and the step of `.rh/CHECKLIST.md`;
- leave project facts (models, commands, paths, budget) in `.rh/env.json` and
  `PLAN.md`; this file is about how the role works, not what this project decided.
"""


# Marks the role contract a file was written against. `rh doctor` warns when a
# role file predates the running CLI, because a stale system prompt is exactly the
# drift this project exists to prevent.
CONTRACT_MARK = f"contract: rh {__version__}"


def _contract_marker() -> str:
    return (
        f"{CONTRACT_MARK} — update this file with the user when rh changes "
        "(`rh doctor` warns when it is stale)"
    )


def default_content(role: str) -> str:
    """Starter content for a role file: role + boundary, generalized (no project facts)."""
    role = (role or "").strip().lower()
    body = _body(role)
    marker = _contract_marker()
    # under the role heading, so `rh agent info` still opens with the title
    if body.startswith("# ") and "\n" in body:
        title, rest = body.split("\n", 1)
        return f"{title}\n\n{marker}\n{rest}"
    return f"{marker}\n\n{body}"


def _body(role: str) -> str:
    if role == "orchestrator":
        return ORCHESTRATOR_CONTENT + TAILOR
    if role == "graphiker":
        return GRAPHIKER_BODY + ROLE_FOOTER.format(role=role) + TAILOR
    scope = ROLE_SCOPE.get(role)
    if scope is None:
        # a role the skill does not define yet: minimal but non-empty
        return (
            f"# {role.upper()} agent\n\n"
            f"Role: <name the job and the phase it serves>\n"
            f"Owns: <files this role may write>\n"
            f"May: <actions allowed>\n"
            f"May not: <actions refused>\n" + ROLE_FOOTER.format(role=role) + TAILOR
        )
    purpose, owns, may, may_not = scope
    return (
        f"# {role.upper()} agent\n\n"
        f"Role: {purpose}\n"
        f"Owns: {owns}\n"
        f"May: {may}.\n"
        f"May not: {may_not}.\n" + ROLE_FOOTER.format(role=role) + TAILOR
    )


def read_role(root: Path, role: str) -> str | None:
    p = _resolve_existing(root, role)
    if p is None:
        return None
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return None


def list_roles(root: Path) -> list[str]:
    names: set[str] = set(STARTER_ROLES)
    d = agents_dir(root)
    if d.is_dir():
        for f in d.iterdir():
            if f.suffix.lower() == ".md":
                names.add(f.stem.lower())
    return sorted(names)


# Marker of the pre-0.1.5 blank scaffold ("Role: <what this agent is for ...>").
# A file still carrying it was never edited, so it is safe to replace with the
# populated starter; a file the Orchestrator has edited is left alone.
_STUB_MARK = "Role: <what this agent is for"

# sha256 of the role files 0.2.6 generated. A file whose bytes still match one of
# these was never edited, so `rh init --force` may refresh it for the running
# version; a file with any user line has a different digest and is kept. Hashes
# cover exact shipped content only — never a file a user could have touched.
PRISTINE_0_2_6 = {
    "orchestrator": "d1cb694abee7f0162b7df81be0ddb9e1422b5110e668fe3359caaecf9bb69703",
    "literature": "df217d449cda3bd47388a885846c4ce993b26c64baa04e19dd8339d14e84068a",
    "researcher": "b5ae36780ad76fe36137e37bba97c5a20fc8483187462c72ae9a85298b99eae5",
    "reviewer": "674f9a081a3e2e49bb4a065f2737367eb00b6fd10fc6af8031c749dfd0781faf",
    "critique": "fb3569b21f8d5aeef222a10acfff82c3feb015aa3ae3037c8394490b784bec0a",
    "writer": "e978869491c517cf0b8161f8885292d431faa8efab84924d4df32b57c965c3db",
    "graphiker": "1d8a6f37a26629a493e3eb0442d390f67869e274f17aeb9f154e5f5c7c909cb4",
}

# `.rh/agent-scaffolds.json`: digest of the file this version wrote, so a
# later release can tell an untouched generated file from a tailored one. It
# lives beside `agents/`, not inside it, so agent globs never see it.
MANIFEST = "agent-scaffolds.json"


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _manifest_path(root: Path) -> Path:
    return paths.rh_dir(root) / MANIFEST


def _read_manifest(root: Path) -> dict[str, str]:
    try:
        data = json.loads(_manifest_path(root).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def _write_manifest(root: Path, manifest: dict[str, str]) -> None:
    path = _manifest_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def _file_digest(p: Path) -> str:
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError:
        return ""


def _is_generated(p: Path, role: str, manifest: dict[str, str]) -> bool:
    """True only for a generated file nobody edited: manifest, or 0.2.6 bytes."""
    digest = _file_digest(p)
    return bool(digest) and digest in (manifest.get(role), PRISTINE_0_2_6.get(role))


GRAPHIKER_CHART_MARK = "The workflow chart — readable without"


def _graphiker_chart_section() -> str:
    """The reader-facing workflow-chart block from the current Graphiker starter."""
    text = default_content("graphiker")
    start = text.index(GRAPHIKER_CHART_MARK)
    end = text.index("\n\nRules carried into every session:", start)
    return text[start:end].rstrip() + "\n"


def _add_graphiker_chart(p: Path) -> bool:
    """Append the chart block to a tailored Graphiker file that predates it."""
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return False
    if GRAPHIKER_CHART_MARK in text:
        return False
    return True


def _is_old_stub(p: Path) -> bool:
    try:
        return _STUB_MARK in p.read_text(encoding="utf-8")
    except OSError:
        return False


def write_all(root: Path, refresh: bool = False) -> list[Path]:
    """Create missing starter roles; with `refresh`, update untouched generated ones.

    A tailored file is never rewritten: only a missing file, a pre-0.1.5 blank
    stub, or bytes that still match a generated version is replaced. That makes
    `rh init --force` an upgrade for the role prompts without losing project
    edits.
    """
    d = agents_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    manifest = _read_manifest(root)
    written: list[Path] = []
    for role in STARTER_ROLES:
        p = role_file(root, role)
        content = default_content(role)
        replace = (
            not p.exists()
            or _is_old_stub(p)
            or (p.exists() and _file_digest(p) == _digest(content))
            or (refresh and _is_generated(p, role, manifest))
        )
        if replace:
            if p.exists() and p.read_text(encoding="utf-8") != content:
                paths.backup_file(root, p)
                p.write_text(content, encoding="utf-8")
                written.append(p)
            elif not p.exists():
                p.write_text(content, encoding="utf-8")
                written.append(p)
            manifest[role] = _digest(content)
        elif refresh and role == "graphiker" and _add_graphiker_chart(p):
            # Additive only: a tailored Graphiker keeps every line and gains the
            # reader-facing chart rules this release introduced.
            paths.backup_file(root, p)
            with p.open("a", encoding="utf-8") as handle:
                handle.write("\n" + _graphiker_chart_section())
            written.append(p)
        elif role not in manifest and _file_digest(p) == _digest(content):
            manifest[role] = _digest(content)
    _write_manifest(root, manifest)
    return written


def write_one(root: Path, role: str) -> Path:
    d = agents_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    p = role_file(root, role)
    content = default_content(role)
    if not p.exists() or _is_old_stub(p):
        p.write_text(content, encoding="utf-8")
        manifest = _read_manifest(root)
        manifest[role] = _digest(content)
        _write_manifest(root, manifest)
    return p


# --- three-way clause refresh -------------------------------------------------
# A tailored role file keeps the project's lines but freezes the clauses shipped
# after it was written. There is no stored copy of the old scaffold, so the old
# clauses are recovered by aligning the file with the current scaffold: the
# shared runs are the scaffold lines it still carries, the gaps are the project's
# own lines. Anything the scaffold added since is inserted at its place, and the
# contract marker is rewritten — additive only, never a rewrite of user text.

# Any release's marker, so a refresh replaces it instead of stacking a second one.
_CONTRACT_LINE = re.compile(r"^\s*contract:\s*rh\s+\d+\.\d+\.\d+.*$")


def _norm_clause(line: str) -> str:
    return re.sub(r"\s+", " ", line.strip()).lower()


def _heading_key(line: str) -> str:
    """Canonical key of a scaffold heading, ignoring parentheticals and punctuation."""
    stripped = line.strip().lstrip("#").strip()
    if not stripped or line[:1].isspace() or stripped.startswith(("-", "*")):
        return ""
    head = re.split(r"\s+\(|:", stripped, maxsplit=1)[0]
    return re.sub(r"[^a-z0-9]+", " ", head.lower()).strip()


def _is_section_heading(line: str, prev_blank: bool = True) -> bool:
    stripped = line.strip()
    if (
        not prev_blank
        or not stripped
        or line[:1].isspace()
        or stripped.startswith(("-", "*", "#"))
    ):
        return False
    low = stripped.lower()
    return stripped.endswith(":") or low.startswith("the launch command for this role")


def _is_boilerplate_heading(key: str) -> bool:
    return key.startswith("tailor for this project") or key.startswith(
        "the launch command for this role"
    )


def _section_starts(lines: list[str]) -> set[int]:
    return {
        i
        for i, line in enumerate(lines)
        if _is_section_heading(line, i == 0 or not lines[i - 1].strip())
    }


def _clause_blocks(
    lines: list[str], lo: int, hi: int, headings: set[int] | None = None
) -> list[tuple[int, int]]:
    """(start, end) line ranges of clauses in `lines[lo:hi]`."""
    blocks: list[tuple[int, int]] = []
    headings = headings or set()
    i = lo
    while i < hi:
        line = lines[i]
        if not line.strip() or i in headings:
            i += 1
            continue
        j = i + 1
        stripped = line.lstrip()
        if stripped.startswith(("- ", "* ")):
            while (
                j < hi
                and lines[j].strip()
                and lines[j][:1].isspace()
                and not lines[j].lstrip().startswith(("- ", "* "))
            ):
                j += 1
        elif stripped.startswith("|"):
            while j < hi and lines[j].strip().startswith("|"):
                j += 1
        else:
            while (
                j < hi
                and lines[j].strip()
                and not lines[j].lstrip().startswith(("- ", "* ", "|"))
            ):
                j += 1
        blocks.append((i, j))
        i = j
    return blocks


def _clause_norm(lines: list[str]) -> str:
    return _norm_clause(" ".join(line.strip() for line in lines if line.strip()))


def refresh_clauses(text: str, role: str) -> tuple[str, list[str]]:
    """Append the current scaffold's missing clauses to a tailored role file.

    Returns `(new_text, changed)`; `changed` is empty when the file already
    matches the running contract. A clause is placed after the scaffold line it
    follows, so the file's own lines keep their order and text; a block already
    present is never repeated. A section whose heading or wording the project
    tailored is left alone — exact-line matching alone treated a reworded
    section as missing and appended a second copy of the whole block.
    """
    from difflib import SequenceMatcher

    scaffold = default_content(role)
    role = (role or "").strip().lower()
    old = [line for line in text.splitlines() if not _CONTRACT_LINE.match(line)]
    new = [line for line in scaffold.splitlines() if not _CONTRACT_LINE.match(line)]
    old_norm = {_norm_clause(line) for line in old if line.strip()}
    old_keys = {
        _heading_key(line)
        for i, line in enumerate(old)
        if line.strip()
        and not line[:1].isspace()
        and not line.strip().startswith(("-", "*"))
        and _is_section_heading(line, i == 0 or not old[i - 1].strip())
    }
    old_keys.discard("")
    old_starts = _section_starts(old)
    old_clauses = [
        _clause_norm(old[s:e]) for s, e in _clause_blocks(old, 0, len(old), old_starts)
    ]
    old_clauses = [c for c in old_clauses if c]

    starts = sorted(_section_starts(new))
    regions: list[tuple[int, int, str]] = []
    if starts and starts[0] > 0:
        regions.append((0, starts[0], ""))
    for pos, idx in enumerate(starts):
        end = starts[pos + 1] if pos + 1 < len(starts) else len(new)
        regions.append((idx, end, _heading_key(new[idx])))

    actions: list[str] = []
    for idx, end, key in regions:
        if not key:
            actions.append("diff")
            continue
        heading_exact = _norm_clause(new[idx]) in old_norm
        if key in old_keys:
            action = "diff" if heading_exact else "skip"
        elif _is_boilerplate_heading(key):
            action = "skip"  # a tailored file removed/replaced the placeholder
        else:
            shared = any(
                _norm_clause(line) in old_norm
                for line in new[idx + 1 : end]
                if line.strip()
            )
            action = "skip" if shared else "new_section"
        actions.append(action)

    last: dict[str, int] = {}
    for i, line in enumerate(old):
        if line.strip():
            last[_norm_clause(line)] = i

    added: list[str] = []
    planned: set[str] = set()
    inserts: dict[int, list[tuple[str, list[str]]]] = {}

    def _anchor_before(j: int) -> int | None:
        for k in range(j - 1, -1, -1):
            line = new[k].strip()
            if line and _norm_clause(line) in old_norm:
                return last[_norm_clause(line)]
        return None

    def _fresh_lines(lines: list[str]) -> list[str]:
        fresh: list[str] = []
        for line in lines:
            norm = _norm_clause(line)
            if not line.strip() or norm in old_norm or norm in planned:
                continue
            fresh.append(line)
            planned.add(norm)
            added.append(line.strip())
        return fresh

    for (idx, end, _key), action in zip(regions, actions):
        if action == "skip":
            continue
        if action == "new_section":
            block = list(new[idx:end])
            while block and not block[0].strip():
                block.pop(0)
            while block and not block[-1].strip():
                block.pop()
            anchor = _anchor_before(idx)
            if not block or anchor is None:
                continue
            fresh_block: list[str] = []
            for line in block:
                norm = _norm_clause(line)
                if line.strip() and (norm in old_norm or norm in planned):
                    continue
                fresh_block.append(line)
                if line.strip():
                    planned.add(norm)
                    added.append(line.strip())
            if any(line.strip() for line in fresh_block):
                inserts.setdefault(anchor, []).append(("section", fresh_block))
            continue
        for bstart, bend in _clause_blocks(new, idx, end, set(starts)):
            lines = new[bstart:bend]
            if all(_norm_clause(line) in old_norm for line in lines if line.strip()):
                continue
            new_norm = _clause_norm(lines)
            if any(new_norm == clause for clause in old_clauses):
                continue
            if any(new_norm in clause for clause in old_clauses):
                continue  # the file already carries this clause, wrapped differently
            partial = any(clause in new_norm for clause in old_clauses)
            if not partial:
                ratio = max(
                    (
                        SequenceMatcher(None, new_norm, clause).ratio()
                        for clause in old_clauses
                    ),
                    default=0.0,
                )
                if ratio >= 0.30:
                    continue  # the project reworded this clause; leave its wording
            anchor = _anchor_before(bstart)
            if anchor is None:
                continue
            fresh = _fresh_lines(lines)
            if fresh:
                inserts.setdefault(anchor, []).append(("clause", fresh))

    marker = _contract_marker()
    stale_marker = next(
        (
            line.strip()
            for line in text.splitlines()
            if _CONTRACT_LINE.match(line) and CONTRACT_MARK not in line
        ),
        "",
    )
    changes: list[str] = []
    if stale_marker:
        changes.append(
            f"contract: rh {__version__} (was {stale_marker.split('—')[0].strip()})"
        )
    changes.extend(added)

    out: list[str] = []
    placed = False
    skip = -1
    for i, line in enumerate(old):
        if i == skip:
            continue  # the blank the marker already accounts for
        out.append(line)
        for kind, block in inserts.get(i, []):
            if kind == "section":
                if out and out[-1] != "":
                    out.append("")
                out.extend(block)
                if i + 1 < len(old) and old[i + 1].strip():
                    out.append("")
            else:
                out.extend(block)
        if not placed and line.startswith("# "):
            if i + 1 < len(old) and not old[i + 1].strip():
                skip = i + 1
            out.append("")
            out.append(marker)
            placed = True
    if not placed:
        out = [marker, "", *out]
    return "\n".join(out) + "\n", changes


def write_refreshed(root: Path, role: str) -> tuple[Path, list[str]]:
    """Apply `refresh_clauses` to one role file, archiving the old bytes first."""
    p = _resolve_existing(root, role) or role_file(root, role)
    text = p.read_text(encoding="utf-8") if p.exists() else ""
    if not p.exists():  # nothing to refresh: a missing file is write_one's job
        return write_one(root, role), []
    new_text, added = refresh_clauses(text, role)
    if new_text != text:
        paths.backup_file(root, p)
        p.write_text(new_text, encoding="utf-8")
    return p, added


def role_file_info(root: Path, role: str) -> dict:
    role = (role or "").strip().lower()
    p = role_file(root, role)
    existing = _resolve_existing(root, role)
    return {
        "role": role,
        "file": str(existing) if existing else str(p),
        "exists": existing is not None,
    }
