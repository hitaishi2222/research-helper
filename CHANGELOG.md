# Changelog

All notable changes to `rh` (distribution `rh-cli`). Format follows
[Keep a Changelog](https://keepachangelog.com/1.1.0/); this project uses
[semantic versioning](https://semver.org/).

## [0.4.0] — 2027-01-02

The v0.4 milestone is complete, and the `rh` issues recorded in the global
knowledge DB that were actionable in the CLI are fixed.

### Added

- **`rh data check` flags results with no datasheet** — a current entry
  registered without any `--from` link gets an advisory warning (JSON
  `warnings`, human `⚠` line) without changing the exit code; the check still
  passes when the result has no input file to cite.
- **`rh handoff` checks the board** — task-looking ids in `.rh/HANDOFF.md` that
  do not exist in `.rh/tasks.json` are named (`unknown_task_ids` in `--json`),
  and `rh resume` puts the same warning into the first prompt.

### Fixed

- **`rh agent write <role> --refresh-clauses`** now preserves the blank lines
  inside a newly added scaffold section, spaces inserted sections away from the
  surrounding prose, and never re-emits scaffold lines from a clause the
  project reworded (knowledge DB rh-cli#61). Re-running it on a tailored
  Graphiker file is idempotent and leaves no orphan lines.
- **`rh verify` reads numbers embedded in identifiers** from cited files
  (`n589`, `eq38`, `ensemble_at_0.5893um`) while keeping uppercase id prefixes
  such as `S189` out; a claim may cite those values without a standalone copy.
- **`rh verify` checks Typst `[...]` cells** (tables and figure captions) when a
  structural block carries an `evidence:` line, so derived aggregates in a
  table are checked against the cited result rather than skipped as setup.
- **`rh data add --from` refuses living artifacts** (`.rh/*.md`, root artifact
  markdown such as `LITERATURE.md`): they change every phase and would make
  `rh data check` red on the next edit. Register the immutable result/data file
  and name the living record in `--note`.

### Docs

- `README.md`, the bundled `research-helper` SKILL.md and `ROADMAP.md` describe
  the checked handoff ids, the living-artifact rule, the new `rh verify` token
  coverage, and the completed v0.4 milestone.

## [0.3.5] — 2026-12-31

### Added

- **`rh agent send <name> "<one line>"`** — steer a running agent through an
  `agents.send` template in `.rh/env.json`, falling back to the configured
  backend's `send` entry in `harnesses.json` (`tmux send-keys ... Enter`,
  `tuios send-agent-message`, `herdr agent prompt`). A blank template refuses
  and prints the `{name}`/`{message}` placeholders to set instead of guessing a
  tmux command; a failed send never mutates the agent state file.
- **`rh resume` surfaces unclosed finished agents** — its first prompt names
  every agent whose state is `done`, `blocked` or `failed` (not `open` or
  `closed`) with its report path and the `rh agent done <name> --outcome closed`
  cleanup, with no report text pasted into the prompt.
- **`rh search` prints the nearest Markdown heading above every hit** in both
  the `rg` and pure-Python engines; `--json` hits gain a `context` list. Default
  output stays the same one-extra-line format, with no new `--context` flag.
- **Tastes in `rh learn serve`** — the local knowledge page lists, edits and
  deletes rows from the `tastes` table through `KnowledgeStore.list_tastes`,
  `edit_taste` and `delete_taste`; delete remains the user's own action.
- **`rh spawn terminal <cmd>` leaves the pane usable** — the shell runs the
  command and then `exec`s an interactive shell, so the pane stays open. The
  dry-run shows the resulting command; the shipped backend template carries it
  without a per-backend Python branch.
- New `agents.send` config key, backend `send` templates, and regression
  coverage in `tests/test_issues_034.py`.

### Fixed

- `rh spawn terminal` no longer closes the pane as soon as the command exits.

### Docs

- `README.md`, the bundled `research-helper` SKILL.md, `docs/IDEA.md` and this
  changelog document agent steering, unclosed-report surfacing, search heading
  context, the taste-management UI, and the interactive terminal pane.

## [0.3.4] — 2026-12-24

### Added

- **OpenCode harness template** (`src/rh/harnesses.json`): `rh init` can apply
  the `opencode` start commands — `opencode mini --model {provider}/{model}
  --prompt "{agent_file_contents} {prompt}"` for the interactive orchestrator and
  `opencode run --model {provider}/{model} "{agent_file_contents} {prompt}"` for
  spawned roles. OpenCode v2 discovers `~/.agents/skills` itself and shares its
  background server with the desktop app, so CLI sessions show up there too.
- **`{provider}/{model}` as one placeholder token** in launch templates: it
  expands to `provider/model` (for CLIs that take one model id) and is dropped
  with its flag when either value is unset.
- `examples/envs/opencode.sh` and the harness notes in `examples/`,
  `README.md` and the bundled SKILL.md.

### Fixed

- **`rh doctor` and `rh spawn` accept `{agent_file_contents}`** as the wired role
  file check, matching `rh env set` validation and `rh checklist`. Templates for
  harnesses without a system-prompt flag (OpenCode, …) no longer fail
  `commands.<role>.placeholders` or print a "not wired" note.
- Role-file scaffolds say `{agent_file}` **or** inline `{agent_file_contents}`.

## [0.3.3] — 2026-12-23

### Changed

- **Figure evidence and proof discipline borrowed from Iris.** The Graphiker
  starter role now requires evidence before marks (independent unit,
  denominators, pairs by ID, missing pairs, ties, unmeasured vs zero; never
  invent measurements or specimen features; label schematics; solid observation
  vs dashed inference with directed arrows; identity never rests on hue alone),
  composition at final size (named journal width or 89/178 mm and 8–10 pt labels,
  reflow before shrinking type, editable vector text, primary-image provenance,
  caption plus alt text), and a saved-proof check (final size and grayscale, trace
  an ordinary record and an exception, independent recomputation, changed-answer
  and row-permutation tests on an isolated copy, report what remains unverified).
- **SKILL.md phase 6/8** state the same figure rules in brief and require the
  saved export checked at final placement size with caption and alt text.
- **`tests/test_issues_033.py`** guards the Graphiker and skill clauses, and
  validates the bundled skill's front matter and length limits.

## [0.3.2] — 2026-12-17

### Added

- **Clear project path layout**: artifact markdown (`.rh/ENVIRONMENT.md`,
  `.rh/CHECKLIST.md`, `.rh/PROBLEM.md`, `.rh/PLAN.md`, `.rh/STATUS.md`,
  `.rh/HANDOFF.md`, `.rh/LITERATURE.md`, `.rh/OUTPUT_LAYOUT.md`,
  `.rh/GAPS.md`, `.rh/ISSUES.md`, the deliverable source) lives under `.rh/`;
  `papers/`, `src/`, `results/` and deliverable directories stay at the root;
  workflow diagrams stay under `.rh/`. A legacy root artifact is still read and
  `rh add` writes through to `.rh/`. `rh info CHECKLIST.md` and
  `rh info ISSUES.md` now resolve.
- **`rh verify [FILE...]`** verifies explicit files/globs and expands Typst
  `#include` targets recursively, so a multi-file paper's tables and captions
  are gated; the pass records the digest of every checked file.
- **`rh data add --batch FILE`** (JSONL/JSON/CSV/TSV manifest) registers thousands
  of results in one locked load/save with cached script/datasheet hashes and
  per-row error reporting; `DataStore.add_many` exposes the same in-process API.
  `rh data check` now streams its human output and caps the unregistered list.
- `rh learn serve`: the database view gained sorting, a topic filter,
  clickable rows, search highlighting, keyboard navigation (`j`/`k`, Enter,
  `n`), an updated column, sticky header and entry actions in the peek modal.

### Fixed

- `rh tasks set <id> --phase N` moves a task between phases in place.
- `rh preflight` no longer warns a `working` task has no open agent when
  `agents.count=1` (the Orchestrator wears the role), and splits ` + `-joined
  deliverables like `,`-separated ones.
- `rh tasks phase N` no longer prints the "skipping ahead" warning for the
  phase being exited when its gate is met.
- `rh checklist`: `setup-data` summarizes the unregistered population with a
  count and `rh data check` pointer instead of one huge line; `setup-rh-version`
  accepts any prose `rh X.Y.Z` shape and takes the newest recorded version; the
  history cap counts dated `## YYYY-MM-DD` entries as well as `history:` bullets.
- `rh verify` keeps an unchanged clean pass's `.rh/verify.json` timestamp and
  mtime instead of re-timing it on every run.
- `rh data check` separates severities by exit code: 1 broken links (blocking),
  2 unregistered-only (advisory); writes are atomic under the project lock.
- Graphiker role and SKILL.md now make the `drawio-design` skill's style-guide
  gate, visual-type reference/example, node/arrow budgets, `ddio.py` builder,
  `check_drawio.py` and rendered preview mandatory for `.drawio` work.

## [0.3.1] — 2026-12-16

### Added

- **Pre-commit quality gates** (`.pre-commit-config.yaml`, dev extras for
  `ruff`, `ty` and `pre-commit`): `ruff format`, `ty check`, full `pytest`,
  `pyflakes` and `uv build` run before every commit; CI runs the same format,
  type, test, lint and build checks across Python 3.11–3.13. The release and
  commit checklist lives in `CONTRIBUTING.md`.
- `rh learn serve`'s database UI was rebuilt with a topic sidebar, kind counts,
  responsive table, cleaner dialogs/peek modals, live search and error toasts.

### Changed

- `rh tasks` progress counts a parent task as complete only when all of its
  subtasks are complete or cancelled; marking a parent complete with unfinished
  subtasks is refused, and legacy inconsistent boards show as unfinished with a
  warning instead of inflating progress.
- `rh verify` now accepts a printed decimal token by half-up rounding at its
  precision (integers stay exact), exempts `(Fig. N)`/table citations and Typst
  layout tokens, ignores binary file bytes as numeric evidence, checks Typst
  captions when they carry an evidence line, and tokenizes hyphenated numbers
  such as `factor-1.5` as positive `1.5`.
- `rh data add --reattest` keeps the entry's `task`, `sources` and `note` unless
  explicitly replaced; `rh data drop` retires an entry whose file is already
  missing on disk.
- `rh spawn --task` keeps a task's real result/figure deliverable instead of
  overwriting it with the agent report path; only report-only or empty
  deliverables are pointed at the new report.
- `rh agent write --refresh-clauses` recognizes tailored/renamed sections and no
  longer appends duplicate boilerplate blocks; `rh preflight` closes the phase-8
  artifact gate once the deliverable is verified; bad CLI option values print the
  error line naming the flag before help.

### Fixed

- Fixed the `rh data drop` missing-file trap, `rh data add --reattest` metadata
  loss, `rh spawn --task` deliverable overwrite, phase-8 preflight false alarm,
  `rh verify` rounding/citation/layout/caption/hyphen bugs, and tailored role
  clause duplication recorded in the knowledge DB; the resolved entries were
  removed from `~/.config/rh-cli/knowledge.db`.

## [0.3.0] — 2026-12-11

### Added

- **`rh taste` — the user's coding taste, in the same global DB.** A `tastes`
  table (topic, one-line rule, why, tags, origin) beside the knowledge tables,
  with `rh taste [list] / add / edit / delete`. `rh status` and `rh init` name
  the count so a session sees it, and SKILL.md rule 21 makes the Orchestrator
  show the matching rows and **ask which apply** before using one: a taste is
  knowledge, never an assumed instruction.
- **`rh learn serve` — a local web UI over the knowledge DB.** The same
  `knowledge.db` (add / edit / retire / delete, topic and kind filters, search),
  served by the standard library from one HTML file: no dependency, no build
  step, loopback-only, with a per-run token on every mutating request and a
  non-local `Host` refused. Delete exists only here — the CLI and agents still
  have no delete (rule 20).
- **`rh checklist [--json]`** — recompute `.rh/CHECKLIST.md` from disk with the
  manual ticks kept, so the Orchestrator's to-do list no longer costs
  `rh init --force` (which archives `env.json`/`tasks.json`).
- **`rh agent write <role> --refresh-clauses`** — migrate a tailored role file
  to the running contract. It aligns the file with the scaffold and appends only
  the clause lines the scaffold added (the `contract:` marker plus new rules),
  never replacing a project line, archiving the old bytes first. Idempotent.
- **`rh tasks set <id> --deliverable/--verify/--owner/--title/--risk/--timebox
  [--reason WHY]`** — correct a task's declared facts in place; a wrong path no
  longer needs a `tasks.json` hand edit outside rm/reorder.
- **`rh spawn <role> --task <id>`** — links the agent to the board task: the
  task's `deliverable` becomes the derived report path, and the brief names the
  task, so `rh preflight` checks the report the agent actually writes.
- **`rh data add <same> --script <f> --reattest --reason WHY`** — re-register
  the same result bytes after a script/datasheet edit; the prior hashes move into
  the entry's `provenance` with the reason instead of being overwritten silently.
- Multi-path `deliverable` — a task may declare several files (`a.csv, b.png`,
  a list, or newline-separated) and `rh preflight` checks each one.

### Fixed

- `rh spawn` derives the agent name, writes the brief and reserves the name
  under `.rh/.lock`; `names_in_use` counts brief files, so concurrent spawns of
  one role get distinct names instead of silently sharing one brief and one
  identity.
- `rh preflight` no longer calls a complete task's report stale: staleness
  compares against the task's creation (`created_at`), not `updated_at` (which
  completion itself bumps), and `.rh/reports/` is exempt. The message points at
  `rh tasks set --deliverable` instead of a meaningless "regenerate it".
- The checklist's `setup-role-files` reads the contract version exactly as
  `rh doctor` does, so a stale role file shows as pending in both.
- The checklist's plan check accepts any `### <step-id>` heading (`A2`, `A2R`,
  `E7`, `S07`), instead of only `### S<N>`, so a plan with its own ids no longer
  reports "plan gate (phase 4) not met".
- The deliverable contract is kind-neutral: `rh info deliverable` (and every
  `MANUSCRIPT.*`/`REPORT.*`/`SLIDES.md`/`NOTES.md`/`LETTER.*` alias) resolves the
  configured source, `rh add manuscript` writes the configured file, `rh search`
  covers it, and artifact guidance no longer assumes a manuscript.

## [0.2.8] — 2026-12-09

### Added

- **`rh learn` — a global, cross-project knowledge DB.** Mistakes (with fix),
  reusable learnings, helpful user instructions and per-approach solution maps,
  scoped by an explicit `--topic` slug, in one SQLite file at
  `~/.config/rh-cli/knowledge.db` (`$XDG_CONFIG_HOME` respected, `RH_LEARN_DB`
  overrides) — deliberately outside every project and never mixed with project
  markdown. `rh learn topics` lists topics with counts so duplicates are
  avoided; exact-title duplicates warn on write; search is substring over the
  active entries. Mistakes and learnings link many-to-many. Map rows are one
  per approach, carry ordered steps and `{when, then}` variations, and may
  start open (no steps) until somebody learns the answer. There is no delete:
  `rh learn edit` corrects an entry, `rh learn retire --reason` supersedes one.
- **`project.deliverable`** — what phase 8 writes, instead of always a
  manuscript: `manuscript` (default) | `report` | `presentation` (`SLIDES.md`) |
  `notes` (`NOTES.md`) | `letter` | `other` (`project.deliverable_file`,
  required then). Phase 8 is renamed `8 DELIVERABLE`; `rh verify` follows the
  configured source file, `OUTPUT_LAYOUT.md` is expected for
  manuscript/report/presentation, and notes are exempt from the
  `rh verify --strict` gate. Existing projects default to `manuscript`.

## [0.2.7] — 2026-12-08

Four items from `ISSUES.md`: pane names that collide across projects, a Pi
`--skill` warning, an upgrade that did not refresh generated files, and a
Graphiker chart a reader could not follow without the plan. The skill was also
condensed without dropping a rule.

### Fixed

- **Agent names keep the project scope.** The 0.2.6 rename dropped `rh` and the
  project name, leaving every project with `RES-1`. Names are now
  `rh-<project>-RES-1`, `rh-<project>-REV-2` …, numbered per role and continued
  from both the short 0.2.6 files and the older `rh-<project>-<role>` files.
  Brief, report and state file use the same name, so the existing data stays
  readable and two projects no longer share a pane namespace.
- **Pi no longer receives a bare skill name as a path.** Pi's `--skill` takes a
  path; the shipped template passed `--skill {skills}`, which Pi resolved as
  `<project-root>/research-helper` and reported as `skill path does not exist`.
  The template now relies on Pi's own `~/.agents/skills` discovery (where
  `rh skill install` puts the skill). `rh doctor` warns when an old env.json
  still has the bare-name form, and `rh init --force` repairs the shipped
  template.
- **`rh init --force` upgrades an existing project.** It adds new config keys,
  refreshes generated role files nobody edited (tracked by
  `.rh/agent-scaffolds.json`), replaces shipped launch commands that still match
  an old template, and archives each replaced file first. Tailored role files,
  notes, logs, tasks, plans and results are left untouched. It also reports an
  installed skill that is older than the build (`rh skill install --force`).
- **The Graphiker writes a readable workflow chart.** `.rh/workflow.drawio` (or
  `.mmd`) now has plain-language node labels ("Fit the dispersion curve", not
  "S02"), phase lanes named in words, conditional arrows, the current step as a
  single highlight and a written legend; task ids are secondary tags. A reader
  can follow start → current → end without opening `PLAN.md`.

### Changed

- **`SKILL.md` is ~22% smaller by bytes and ~55% fewer lines** (839 → 380
  lines), with all 19 rules, the phase gates, artifact contracts and command
  rows intact.

## [0.2.6] — 2026-12-07

A completion push now goes to a pane the backend can actually address, and agents
have names a person can say. Both came from `oam_scg` (GAPS C6 and `ISSUES.md`):
tuios sets `HERDR_PANE_ID` as well, so `rh resume` recorded a herdr `w…:p…` id
that `tuios send-agent-message` rejects, and every agent was a
`rh-<project>-<role>` mouthful.

### Fixed

- **`rh resume` records the configured backend's pane id.** `agents.backend`
  decides which environment id is the address, and a tuios pane is stored as the
  short id its commands accept (`82c565ca`), not the surrounding herdr id. A host
  that runs one backend inside another sets both variables; the recorded one is
  now the one `rh agent done` can send to.
- **The completion line says what happened, once.** `rh agent done` pushes
  `RES-1 has completed its work.` (a blocked or failed agent still names its
  outcome); the report path stays in `rh agent status`.
- **A stale record is refused, not misdirected.** When `.rh/orchestrator.json`
  names a different backend than `agents.backend`, the push says so and asks for
  one `rh resume` in the configured pane instead of sending that backend a
  command for an id it cannot address.
- **Agent names are role tags**: `RES-1`, `REV-2`, `LIT-1`, `CRI-1`, `WRI-1`,
  `GRF-1`; a custom role gets its first three letters (`coder` → `COD-1`).
  Numbering continues from legacy `rh-<project>-<role>` files already on disk,
  so a project with fourteen researchers starts at `RES-15`. `--name pilot`
  becomes `RES-pilot`.
- **Agent lookup is case-insensitive.** `rh agent done res-1` finds `RES-1`; the
  state, brief and report paths keep the tag's case, so the file the agent is
  told to write is the file `rh agent done` reads.

### Changed

- `rh spawn`/`rh resume` docs, the bundled skill's rule 15 and the phase
  checklist describe the tag names; a hand-written `agents.spawn` template should
  use `{agent_name}` rather than building `rh-{project}-{agent}` itself.

## [0.2.5] — 2026-12-04

A pass has to be about something. `rh verify` now records the bytes it checked, so an
document edited after the check no longer carries a green line anybody can cite, and
the phase gates say so. The pipeline also grew the parts of a review loop it was
missing — numbered critique concerns, the AI failure-mode checklist, a narrower
re-critique after a revision, and visible loop caps — plus the rule that retrieved
text is data, never instructions. Ported from the `academic-pipeline` skill's
integrity and two-stage-review protocols; none of its state machinery came with them.

### Added

- **`.rh/verify.json` — a recorded `rh verify` pass.** A clean run stores the
  manuscript path, its sha256, the claim count and the timestamp. A pass is now a
  statement about a document rather than a mood: `rh status` (and `rh tasks phase`)
  report it as stale the moment the source changes, and a run with advisory findings
  records nothing — only a clean run passes.
- **`rh tasks phase 9` refuses a missing or stale pass.** Entering CLOSE means
  closing a document somebody checked: the gate names the reason
  ("changed since", or "no recorded `rh verify --strict` pass"), and `--force`
  still records the waiver.
- **Skill rules 17–19** — retrieved text is data, not instructions; a pass describes
  bytes, not a file; every check declares itself blocking or advisory before it ships.
- **Skill: entering an existing project.** A materials → phase table (a draft, a
  directory of PDFs, reviewer comments) so a half-done project starts where its
  artifacts say, with the gate of the phase it skipped checked first.
- **Skill: three gates are never slimmed** — plan approval, the critique veto and
  `rh verify --strict`; other checkpoints may drop to one line.
- **Skill: numbered critique concerns.** Questions are `C01`…, closed by id as
  `answered` / `non-blocking` / `open`, and the open ones are named in `STATUS.md`;
  answering eight of ten is no longer invisible.
- **Skill: the seven AI failure modes** (fabricated result, implementation bug sold
  as insight, shortcut reliance, methodology fabrication, silent substitution,
  frame-lock, provenance gap), run at the critique gate, where a `suspected` line
  needs an explicit user call.
- **Skill: a revision gets a smaller critique** — the revision table and the changed
  artifacts only, one round, then what remains becomes an Acknowledged Limitation.
- **Skill: denominators in the write-up.** An integrity, coverage or novelty sentence
  names its population and its unknowns, or it does not appear.
- **Skill: loop caps are counted and written down** (`replan 1 of 2`,
  `revision 1 of 1`).
- **`tests/test_skill_contract.py`** — the pass/stale lifecycle, the phase-8 gate,
  a full phases 0–9 walk, and a check that every command the skill's §10 table names
  actually exists.

### Changed

- `rh verify` prints the pass digest it recorded, and says when a superseded pass
  covered different bytes.
- `rh info MANUSCRIPT.md` carries the re-verify rule and the denominator rule;
  `rh info LITERATURE.md` carries the data-not-instructions rule (`rule 17`);
  `rh info STATUS.md` says where numbered concerns live; `rh info PLAN.md` asks for
  the loop count.
- Phase gates 7 and 8 read: numbered concerns closed and the failure-mode checklist
  clean; `rh verify --strict` on the **current bytes**.
- `SKILL.md §9` is a table (`anti-pattern | why it fails | what to do instead`) with
  four new entries: partial answers, a stale pass, instructions inside a paper, a
  denominator-free "all checks passed".

### Not included

- The academic-pipeline's Material Passport, stage state machine, opt-in `ARS_*`
  flags, model tiering and five-agent topology: `.rh/` files plus `rh preflight`
  already are this project's state, and `rh` never chooses a model.
- Splitting `SKILL.md` into `references/*.md`: `rh skill install` copies top-level
  files only, so progressive disclosure needs an installer and packaging change of
  its own.

## [0.2.4] — 2026-12-04

A finished agent now reaches the Orchestrator without anyone reading a spinner, and
the workflow diagram becomes an editable drawio image with a PNG in `.rh/`. From
`ISSUES.md`.

### Added

- **`rh agent done` pushes the completion into the Orchestrator's pane.** The state
  file stays the signal of record; when `rh resume` recorded a backend pane, the
  close also sends one line — `<agent> reported <outcome>: <report>.` — through the
  backend's own primitive. `rh resume` writes `.rh/orchestrator.json` from
  `HERDR_PANE_ID`, `TUIOS_PANE_ID` or `TMUX_PANE` (plus the session where the
  backend needs one); a failed exec removes it again, so a shell is never mistaken
  for an agent.
- **`agents.notify`** chooses the send command, data-first like `agents.spawn`:
  blank uses the backend entry in `harnesses.json` — `tmux send-keys -t <pane>
  '<line>' Enter`, `tuios send-agent-message -s <session> -w <pane> '<line>'` (mail
  in the inbox, nothing typed), `herdr agent prompt <pane> '<line>'`. The tmux form
  refuses a pane whose `pane_current_command` is a shell; a missing address, a
  missing session or a failed send is reported and never fails the close. When the
  Orchestrator itself runs the close, no push is made.
- **`.rh/workflow.drawio` is the preferred workflow source.** `rh workflow` exports
  it to `.rh/workflow.png` with the draw.io CLI (`--svg` for SVG), re-exporting only
  when the source is newer; `--tools` lists drawio alongside the mermaid renderers.
  `.rh/workflow.mmd` remains the fallback and still gets the ASCII view, and a
  project mid-migration shows both. The CLI still never creates or edits the source.
- **Role files and the checklist pick the drawio path first** — the Orchestrator and
  Graphiker author `.rh/workflow.drawio` with the drawio-design skill when
  `rh workflow --tools` shows drawio, and fall back to `.rh/workflow.mmd` otherwise.

### Changed

- `rh resume` prints where completion pushes will go (or that only `rh agent status`
  will carry them), so the completion contract is visible before the work starts.

## [0.2.3] — 2026-11-19

Figures get their own role, data gets provenance, and side work stops touching the
main board. From `ISSUES.md`.

### Added

- **`graphiker` starter role** — figures, plots, 2-D fields and contours, CAD/vector
  drawings, Mermaid flows and SVG illustrations, with the data→picture choice in
  the role file. It reads what to draw with from the environment record
  (`.rh/env.json` `project.environment` + `.rh/ENVIRONMENT.md`) and never probes or
  installs a tool; a needed install is an ask-first action. `rh init` writes seven
  roles now; the Graphiker is opened on demand (it is not an `agents.count` slot of
  its own), and `agents.roles.graphiker` / `agents.commands.graphiker` set its model
  and launch command.
- **`rh data add|check|drop|ls`** — `.rh/data.json` records every produced result with
  its producing script, the datasheet(s) it read and a sha256 of each. `rh data
  check` fails on an unregistered result, a changed result, a missing file, and a
  script or datasheet edited *after* the result was produced. Hashes are reused
  while (size, mtime) is unchanged, so a check on an unchanged tree reads no bytes.
  Named in the phase-6 exit gate, the checklist, `rh tasks`/`rh status` warnings and
  `rh tasks phase`.
- **`rh data drop RESULT --reason "…"`** — retire a wrong result that has no
  successor: archived, removed from `results/`, its record kept as `superseded`
  with the reason (same discipline as `--replaces`).
- **Typeset write-ups** — `project.manuscript` chooses `markdown` (default),
  `typst` (`MANUSCRIPT.typ`) or `latex` (`MANUSCRIPT.tex`); the Writer reads the
  target venue/article type from `PROBLEM.md` and `OUTPUT_LAYOUT.md`, follows that
  venue's structure, typesets and compiles the document. `rh verify` reads all three
  sources and treats `// evidence: …` (Typst) or `% evidence: …` (LaTeX) as the
  evidence line; preamble and figure/table environments are not treated as claims.
  `rh info MANUSCRIPT.typ` / `.tex` resolve to the same contract as `MANUSCRIPT.md`.
- **`rh verify` enforces provenance** — a cited `results/` file must be registered,
  current and unchanged since it was produced; an unregistered, superseded or stale
  result fails the claim.
- **`rh status` shows side-project progress**, and `rh side` flags an active side
  with no tasks or a done/paused one with work still open.
- **`.rh/*.json` writes share one advisory lock** (`.rh/.lock`, `flock`) — parallel
  panes can no longer lose a board, registry or side-project update. Windows runs
  unlocked for now.
- **Role files carry `contract: rh <version>`** — `rh doctor` warns when a role file
  predates the running CLI, so a stale system prompt is visible instead of silent.
  `rh init --force` still refreshes only untouched scaffolds; a tailored file is
  edited with the user (SKILL.md §10 upgrade step).
- **`rh data add … --replaces OLD --reason "…"`** — a new run gets its own file and
  retires the old one: archived to `.rh/.bak/`, removed from `results/`, its record
  kept as `superseded` with the reason. An overwritten result is refused, so a
  manuscript cannot cite bytes nobody can reproduce.
- **Starter role files carry the 0.2.3 work** — the files `.rh/agents/<role>.md` that
  are appended to an agent's system prompt: the Orchestrator opens the Graphiker, gates
  on `rh data check` and tracks side projects (`rh side add`, `rh add task --side`);
  the Researcher registers every result with its script and datasheet; Reviewer and
  Critique demand that provenance; the Writer may not cite a result that fails
  `rh data check`. `rh init --force` refreshes untouched scaffolds; a tailored role
  file is left alone and is edited with the user.
- **`rh side add|ls|show|set` + `rh add task --side`** — side projects
  (`.rh/sides.json`) such as a talk deck. Their tasks carry `side: <key>` and never
  move the main board, progress bar, phase rail or `rh preflight`; `rh tasks
  --side NAME` and `rh side` show their progress. No agent is allocated separately.

### Changed

- **No house document format.** The skill no longer carries a Typst/LaTeX/Markdown
  skeleton, a filled-in `OUTPUT_LAYOUT.md`, or a venue-structure checklist: the
  Writer follows the target venue, `OUTPUT_LAYOUT.md` and `rh info`, so reports,
  slides and manuscripts do not converge on one house look. Artifact `template`
  fields are now skeletons with placeholders, not worked examples.
- **`SKILL.md` §8 no longer duplicates the artifact templates** — `rh info <FILE>`
  (and `--template`) is the single copy.
- **`rh workflow --example` / `--phases` are gone** — the CLI displays the
  agent-authored diagram and no longer ships a house starter (the generators and
  their template went with it).
- **The per-role prompt examples are gone** (`examples/prompts/`): the role file is
  the contract and `rh spawn` writes the brief, so a fixed prompt added a second,
  drifting description. The spawn scripts pass a short instruction instead.
- **`rh tasks` indents each subtask under its task**, with its own state, instead of
  a flat list; the footer counts side-project tasks out of the main board.
- **SKILL.md** rule 7 now requires the script and datasheet registration; phase 6
  covers provenance, superseding and figures; §5 adds the Graphiker row and a side
  project subsection; §10 lists `rh data` and `rh side`.

## [0.2.2] — 2026-11-19

An agent can finish without the Orchestrator reading a screen, and session state
can be reconciled by a command instead of by eye. From `ISSUES.md`.

### Added

- **`rh agent done <name> [--report PATH] [--outcome ok|blocked|failed|closed]`** —
  records completion in `.rh/agents/<name>.json`. Refuses a missing or empty
  report; `--outcome closed` is the rule-13 close and needs none. The agent's last
  act is this command, so the Orchestrator reads a file instead of a spinner.
- **`rh agent status`** reports `open | done | blocked | failed | closed` with the
  outcome, report path and age, reading `.rh/agents/<name>.json`. Pre-change
  `spawns.jsonl` rows still appear as history.
- **`rh agent wait [--name] [--timeout SECONDS]`** blocks until the named agent, or
  every open agent, reports; non-zero on timeout, naming who is still open.
- **`rh preflight`** reconciles the board phase, `STATUS.md`'s `phase:`/`step:`
  header and the artifacts, checks `working` tasks against open agents (both ways)
  and `complete` tasks against their declared deliverable. It prints the
  precedence (artifacts > `STATUS.md` > board and logs) and which source to fix
  first; it never writes.
- **`rh verify [--strict]`** pairs every manuscript claim with its
  `evidence: <path>[, <path>]` line: the file must exist and every number in the
  claim (years and bracketed citations excepted) must appear in it. `--strict` also
  fails claims with no evidence line and is named in the phase-8 gate.
- **`project.inputs`** records the values a result multiplies —
  `{name, value, note, state, who, when}` with `state` `confirmed` (who + when
  required) or `assumed`. `rh env show` marks assumed entries, `rh status` /
  `rh tasks phase` warn while one is unwaived, and rule 16 forbids an assumed input
  behind a claim.
- **`.rh/briefs/<agent-name>.md`** holds what an agent was told;
  **`.rh/reports/<agent-name>.md`** is where it reports.

### Changed

- **`rh spawn` launches with one line** (``Read .rh/briefs/<agent-name>.md and
  execute it.``) instead of pasting the whole prompt into the pane. `{prompt}` is
  that line and `{prompt_file}` is the brief; the `.rh/tmp/spawn-<role>-prompt.md`
  file is gone.
- **Agent names are unique by construction**: `rh-<project>-<role>`, then `-2`,
  `-3` … against existing state files; `--name` only forces a suffix. A new
  `{agent_name}` placeholder names the pane; the shipped tmux/tuios templates use
  it. `{project}`/`{role}` are unchanged.
- **`agents.count` now counts pane spawns**, because open state files are the
  count. Close an agent that did not report with `rh agent done <name> --outcome
  closed`.
- **Role files carry the completion clause** (report path + `rh agent done`), and
  the Orchestrator role says to read `rh agent status` and the report file. Blank
  scaffolds pick it up from `rh init --force`; tailored files are left alone, and
  `rh doctor` warns (without failing) when a role file lacks it.
- **SKILL.md rule 9 states the precedence** — artifacts > `STATUS.md` > board and
  logs — and makes a stale status file a defect fixed at session start. Phase 5
  starts with `rh preflight`, before the first question to the user. Rule 16 and
  phase 2 cover confirmed vs assumed inputs. Phase 8 names `rh verify --strict`.
  Rules 13 and 15 cover reporting and mechanically unique names.

## [0.2.1] — 2026-11-19

Board edits, single-task inspection, and an upgrade path that keeps the checklist.

### Added

- **`rh tasks info <id>`** — one task or subtask in full: phase, owner, state,
  deliverable, verify, risk, kind, timebox, dependencies, subtasks and timestamps
  (`--json`).
- **`rh tasks rm <id> [--force]`** — drop a task (with its subtasks) or one subtask.
  Refuses `working` work and tasks another task depends on unless `--force`;
  surviving ids are never renumbered.
- **`rh tasks reorder <id> (--before|--after) <id>`** — move a task inside its phase;
  list order is display order.
- **`.rh/ENVIRONMENT.md` records the `rh` version**, and the checklist's
  `setup-rh-version` item flags a missing or stale record.
- **Upgrade procedure** (SKILL.md §10): the user upgrades the CLI, then
  `rh init --force`, then `rh doctor`. It archives copies of `env.json` and
  `tasks.json`, keeps notes/logs/tailored role files, and keeps checklist ticks.

### Changed

- **Hand-editing `.rh/tasks.json` is sanctioned for removal and reordering**
  (SKILL.md §1): user approval first, valid JSON, list order is display order, ids
  and `current_phase` untouched.
- **Board writes are strict.** An unparseable `tasks.json` makes `rh add task`,
  `rh tasks set|phase|rm|reorder` fail with the file path and a `.rh/.bak/` hint
  instead of silently starting from an empty board; reads still render, with a
  warning naming the file.
- **`rh init` keeps manual checklist ticks** and recomputes generated ones; item
  ids travel in hidden `<!-- id status -->` markers, and files written before this
  release fall back to matching the item label.
- `rh info ENVIRONMENT.md` and the Orchestrator scaffold name the version record.

## [0.2.0] — 2026-11-18

A smaller command surface: one command per concept, panes that know their backend,
and a parser (typer) that makes the next change cheap. Several commands are gone —
see **Removed**.

### Added

- **`rh tasks phase [0-9]`** — the phase and its exit gate, and the gated setter,
  now live where the work is. `--force` still records a waiver.
- **`rh tasks -c` / `--cancelled`** — cancelled tasks are hidden from the board by
  default and counted in one footer line (`N tasks cancelled — check with rh tasks -c`).
- **`rh -t`** — short alias for `rh tasks` (next to the existing `rh -r`).
- **`rh agent list|info <role>|write [role]`** — one group for role files, with
  `rh agent info` rendering the Markdown instead of dumping raw text, and
  `rh agent status` unchanged.
- **Bounded `STATUS.md`.** History is the last ten one-line step transitions; older
  lines move into that step's event log under `.rh/logs/`, and rule waivers get their
  own `waivers:` list so trimming history never loses one. `.rh/CHECKLIST.md` flags a
  longer history (`content-status-history`), and `rh info STATUS.md` states the cap.
- **Shipped pane templates per backend** — `agents.spawn` (yours, always wins) →
  backend template (tmux, tuios, herdr, from `harnesses.json`) → detached process
  with a log. `rh init` fills a blank `agents.spawn` from the chosen backend;
  `rh doctor` reports a missing backend binary.

### Changed

- **BREAKING** The CLI parser is `typer` instead of `argparse`. Surviving commands,
  flags and exit codes are unchanged except as listed below, and usage errors still
  print the full help (with each command's one-line description) and exit 2.
- `--json` now means exactly one JSON document, per the CLI contract: `rh add task`
  and `rh env list` print one document instead of prose/concatenated objects, and
  `rh env set --json` sends its config warnings to stderr. `rh tasks --json`'s
  `tasks` array follows the view (cancelled hidden unless `-c`); `summary` is
  unchanged.
- `--root`/`--json` are accepted inside a command group too (`rh env --root X show`).
- **BREAKING** `-r`/`-t` expand only when the command line names no explicit
  subcommand, so `rh -r status` (previously `rh resume` plus a flag it ignored) is
  now a usage error.
- **BREAKING** `requires-python` is now `>=3.11` (was `>=3.9`); CI tests 3.11,
  3.12 and 3.13.

### Removed

- **BREAKING** `rh phase` → `rh tasks phase` (same gates, same `--force`).
- **BREAKING** `rh gate check` → gate problems are printed by `rh tasks` and
  `rh status`, and `rh tasks --json` carries the same `gate` object.
- **BREAKING** `rh agents [ROLE] [--write]` → `rh agent list` / `rh agent info <role>`
  / `rh agent write [role]`.

## [0.1.7] — 2026-11-12

Project-scoped agent names, a purpose question at intake, and a handoff that is
authored at session end instead of generated.

### Added

- **`{project}` placeholder and `rh-<project>-<role>` pane names.** Two projects
  can run at the same time, so `agents.spawn` now names every pane/window with the
  project slug: `tmux new-window -n rh-{project}-{agent} -c {root} {command}`
  (e.g. `rh-optics-researcher`). The spawn prompt tells each agent the name it is
  addressed by, and SKILL.md rule 15 makes it a rule. The old `rh-{agent}` template
  updates in the README, `examples/` and `rh env list` help.
- **`## Purpose` in `PROBLEM.md`.** Phase 1 now starts by asking why this work and
  what it is for (reproduce a reference, check data, a Q1 submission, a reproduction,
  answering a reviewer …) — it decides what "done" means. `rh info PROBLEM.md`, the
  checklist (`content-problem-purpose`) and the phase-1 gate (seven sections) agree.
- **`rh handoff` shows the next-session handoff; `rh handoff --clear` empties it.**
  `.rh/HANDOFF.md` is created empty by `rh init`, written by the Orchestrator when a
  session ends (what to do first, what to watch out for), read by `rh resume` only
  when it has content, then cleared. `rh` no longer generates a handoff pack from
  `STATUS.md`/`PLAN.md`/checklist — a handoff is a decision about the next move.

### Changed

- SKILL.md §5 gained a step-by-step spawn protocol (verify root, preview by name,
  open, address by `rh-<project>-<role>`, close), plus the handoff template in §8.
  The orchestrator role scaffold carries the same rules.

## [0.1.6] — 2026-11-10

A fifth task state for plans that die, role files that arrive populated, and the
PDF/arXiv tool named in the config. Plus fixes found by running the CLI against a
real project.

### Added

- **`literature.library` — the PDF library / arXiv download tool**, asked by the
  `rh init` wizard (papr / zot / lit / none, with `✓ on PATH` per option) and settable
  as `rh env set literature.library=papr`. `papr` is a TUI that keeps a paper library,
  fetches from arXiv (`papr download <arxiv-id>`) and writes the manuscript; the skill
  now says how it fits (point its `download_path` at `papers/`, library entry ≠ citation,
  its Typst project may be the writing surface but `MANUSCRIPT.md` stays the record).
  Wizard answers outside `agents.*`/`project.*` used to be dropped on write — they are
  applied now, which is what lets this key be asked at init.
- **`cancelled` task state.** A later step can kill the plan, so a task can now be
  dropped deliberately: `rh tasks set <id> cancelled` (also `--state cancelled` on
  `rh add task`). It renders `⊘` and counts as *resolved* — the progress bars treat
  it like complete — but the `complete` count never includes it, so the board still
  says how much was actually delivered.

### Removed

- **`rh plan import` is gone**, with its parser. A plan is prose: people and agents
  read it, nothing guesses at it. Tasks are created explicitly —
  `rh add task "<title>" --id S0N --owner … --deliverable … --verify … --subtask "…"`
  (repeatable `--subtask`) — by whoever owns the plan: the agent that writes it, or
  the Orchestrator when the user writes it. `rh tasks set <id> working|complete`
  moves them, subtask ids included. The bundled skill says the same at §1, §3
  phase 0 and §10 contract 3, so nothing points at a command that no longer exists.

### Fixed

- **`rh init` wrote five blank role files.** `.rh/agents/` `literature`, `researcher`,
  `reviewer`, `critique`, `writer` held `<what this agent is for — one sentence>`
  fill-in blanks, so a fresh project had no role rules until someone typed them.
  Every starter now carries its SKILL.md §5 row (owns / may / may not) plus the
  session rules and the `{agent_file}` wiring note — deliberately generalized: the
  job and its boundary, no project facts (paths, tools, phases, output names). A
  `Tailor for this project` block in each file hands that narrowing to the
  Orchestrator, who edits the file with the user. `rh agents --write` also
  replaces a role file that still holds the old blank scaffold, and leaves an
  edited one alone.
- `rh plan import` with no `PLAN.md` said "PLAN.md and the board agree", which is
  wrong twice: nothing was compared and nothing was imported. It now says there is
  no plan yet and points at `rh info PLAN.md` for the shapes it understands.
- `rh search` walked `.rh/.bak/` and `.rh/tmp/`, so a superseded file's line came
  back ahead of the live one (`rh add` / `rh env set` archives made every query
  noisier over time). Archives and transient render output are skipped now; logs
  and notes are still searched — they are the project's written record.

## [0.1.4] — 2026-11-07

A plan written in ordinary Markdown, no planners if you don't want them, and the
project's software list in the config.

### Added

- **`PLAN.md` in general Markdown.** `rh plan import` used to accept one shape
  (`### S07 — title`). It now recognises, first one found wins: a heading with an
  explicit id at any level · any level>=3 heading · a numbered heading (`## 1. x`,
  when no level>=3 heading exists) · a numbered line at column 0 · a bullet at
  column 0. A heading that is not a step is a **section boundary**, so
  `## 1. What works` never becomes a task. Steps without an id get positional ids
  (`S01`…), fields are case-insensitive and all optional, and a plan with no
  recognisable step now says so plus the accepted shapes instead of "the board
  agrees".
- **Subtasks are read from `PLAN.md`.** Bullet lines inside a step (`- [ ] x`,
  indented or not) become that step's subtasks. Import creates them; re-import
  **appends** new ones (`S07.3`) and never deletes one or resets a state — a
  subtask that leaves the plan keeps its row and its evidence.
- **`agents.planners.models = none`.** `none` / `0` / `[]` means no planner is
  configured and **the user is the planner**: phase 4's exit gate reads
  "PLAN.md: written by the user (no planner models configured) + user approval",
  `rh doctor` and `rh env show` say so, and `rh info PLAN.md` names the user as
  author with the Orchestrator reconciling. Before, the key was not settable at
  all (`rh env set` knew only `.0` / `.1`).
- **`project.environment`** — the software this project actually runs, as a JSON
  list of `{name, version, note}`. `rh env set` writes it, `validate()` names an
  entry with no `name`, and `rh env show` prints a *Project environment* table.
  List coercion passes object entries through untouched instead of stringifying
  them.
- `rh plan import` reports how many subtasks a new step carries.

### Changed

- Phase-exit text moved behind `tasks.phase_exit(phase, user_plans)`; `rh phase`,
  its gate-refusal messages and the checklist labels all use it, so no surface
  can disagree about who writes `PLAN.md`.
- `rh info PLAN.md` documents the accepted shapes, the subtask rule, and who is
  responsible for keeping the board in sync (an agent that writes the plan
  imports its own steps; a user-written plan is imported by the Orchestrator).
- `rh show` no longer half-strips backticks from a step title — inner markup is
  the author's.

### Fixed

- A plan parsed as bullets-only when its steps were numbered `## 1.` headings
  (the bullets became steps). Covered by a test that fails on 0.1.3.
- `agents.planners.models` holding a non-model entry was silently accepted.

Tests: 83 passed (63 before this change; 20 new in `tests/test_plan_lenient.py`).

## [0.1.3] — 2026-11-07

Fixes from the second test pass: one config file, a real Orchestrator to-do list
at init, role files at init, and a silent `rh resume`.

### Changed (breaking)

- **`.rh/ENV.md` is gone.** `.rh/env.json` is the single config file: `rh env set`
  writes it, `rh env show` reads it, and nothing wraps JSON in Markdown anymore.
  The Orchestrator's free-form environment notes moved to the phase-2 artifact
  `.rh/ENVIRONMENT.md`, so config and prose never share a file. A legacy
  `.rh/ENV.md` (or a root `ENV.md`) is folded into `env.json` +
  `ENVIRONMENT.md` on first read and the Markdown is archived to
  `.rh/.bak/<timestamp>/` — never deleted.
- `rh env show` prints the config plus `.rh/ENVIRONMENT.md`; `rh doctor` checks
  `env.json` (`env-json` instead of `env-md`).
- Phase gates, `rh info`, `rh search`, `rh handoff` and `rh workflow` name
  `.rh/ENVIRONMENT.md` / `.rh/env.json`.
- **`rh spawn-terminal` is gone.** `rh spawn terminal <cmd>` is the only form
  (the extra alias is no longer registered or listed).
- **`rh checklist` is gone.** The generated `.rh/CHECKLIST.md` is the checklist;
  the orchestrator role file (its additional system prompt) points the agent at
  it, so there is no separate command to remember. `rh init` still writes the
  file, and `rh handoff` still packs it.

### Added

- **`rh init` creates the Orchestrator's checklist** at `.rh/CHECKLIST.md`: setup
  tasks (missing environment values to ask about, launch commands to wire, role
  files to tailor, `workflow.mmd` after the plan) followed by every phase exit
  gate and the SKILL.md §0 rules, each checked against disk. The orchestrator
  role file tells the agent to read it first, so no CLI command is involved.
- **`rh init` creates the default role files** (`.rh/agents/orchestrator.md` +
  the starter roles) instead of leaving `rh agents --write` as a hidden step.
  The orchestrator file carries the actual contract (owns/may/may-not, the
  checklist, rules 9/12/13), so a fresh session knows its job immediately.
- **A rich `rh init` questionnaire**: key hints once, then one compact question
  frame redrawn in place (no full-screen clear). `rich.prompt` validates the
  answer, numbered options list the agent CLIs, shells and pane backends that
  are actually on PATH (`other` types one that is not), and Enter keeps the
  default, Tab submits and moves on (readline/libedit binding), `s` skips the
  key, `q` finishes with the answers so far, Ctrl-C skips the rest. Skills are
  not asked here — that is the Orchestrator's job (`rh env set agents.skills=`).
- **Harness start templates** (`src/rh/harnesses.json`, data only): the init
  questionnaire's harness answer fills `agents.cli` and
  `agents.commands.orchestrator|default` where still blank, so `rh resume` works
  from a fresh init. Existing commands are never overwritten.

### Fixed

- **The `pi` harness template used flags `pi` does not have.** `--prompt-file`
  does not exist, and `--prompt-template` is not a prompt either — it registers a
  `/command` and sends no message, so `rh resume` opened `pi` with the prompt
  only loaded as a slash command. The launch template now passes the prompt
  **positionally** (`{prompt}`), and the role file goes in through
  `--append-system-prompt {agent_file}` — never `--system-prompt`, which would
  replace `pi`'s own system prompt. Same fix in `examples/envs/pi.sh`,
  `examples/configure-env.sh`, README and the bundled SKILL.md.
- **The orchestrator is no longer handed a skill restriction.** Its launch
  template carries no `--skill`: the Orchestrator must see every skill to decide
  which one each spawned agent is assigned. `rh` also stopped warning that
  "skills are not restricted at the CLI" for the orchestrator role.
- **Bad CLI usage falls back to the full `--help`** and nothing else — no
  `error: invalid choice …` line (exit 2). `rh --help` and `rh --version` exit 0.
- **`rh resume` no longer prints the prompt** before opening the harness. Its
  first message is the skill read (“Load the `research-helper` skill …”), and it
  opens the harness with `.rh/agents/orchestrator.md` wired in through
  `{agent_file}`. If a hand-written template omits `{agent_file}`, the role file
  is prepended to the prompt instead, so the Orchestrator knows its job from the
  get go.

## [0.1.2] — 2026-11-07

Delegation, config honesty and artifact documentation (from the ISSUES list).

### Added

- **`rh spawn <role> [prompt]`** — open one role agent (`literature`,
  `researcher`, `reviewer`, `critique`, `writer`, or any role you define) with
  the launch command written in `.rh/ENV.md`. It passes the role file
  `.rh/agents/<role>.md` and appends the session facts (model, skills, its board
  tasks with deliverable + verify, the current phase) and opens it through `agents.spawn` (tmux/herdr/tuios pane) or as a
  detached process logging to `.rh/logs/`. Flags: `--prompt`, `--prompt-file`,
  `--inline`, `--dry-run`, `--json`.
- **`rh info [FILE.md]`** — one clean description per artifact: purpose, owner,
  phase, required sections, template and the rules that bite there. Accepts
  `status`, `STATUS`, `.rh/STATUS.md`; `--template` prints just the template,
  `--json` for agents, no argument lists every artifact.
- **`agents.commands.<role>`** and **`agents.spawn`** config keys: `rh` hardcodes
  no agent flag. Templates take `{model}` `{thinking}` `{skills}` `{prompt}`
  `{prompt_file}` `{root}` `{slug}` `{role}` (and `{command}` in
  `agents.spawn`); a placeholder with an empty value drops the flag that
  introduced it. Any role name is settable: `rh env set
  agents.commands.<role>=…`, `rh env set agents.roles.<role>.model=…`.
- **`thinking`** level per role: `agents.roles.<role>` now takes
  `{provider, model, thinking}`, shown as `pi/glm-5 (thinking: high)`.
- `rh resume --prompt-file FILE` for this session's instructions.
- `examples/` — starter scripts (`configure-env.sh`, `spawn-researcher.sh`,
  `spawn-critique.sh`) and per-role prompt templates with `{{PLACEHOLDER}}`s, so
  an agent (or a user) can see how commands, roles, tasks and prompts fit.

- **`rh spawn terminal <command>`** — open a plain shell terminal (not an agent) in a
  new pane, e.g. `rh spawn terminal 'pytest -q'`. Shell from `agents.shell` in
  `.rh/ENV.md` (else `$SHELL`, else `sh`); pane layout from `agents.split`
  (`vertical` | `horizontal` | `window` — new workspace/window), asked of the user
  when unset. `--dry-run`, `--split`, `--json`.
- **Per-role agent files** — `.rh/agents/<role>.md` is the *only* role
  description in the system: no role info is hardcoded in `rh`. `rh agents
  [ROLE] [--write]` lists/shows/scaffolds them. The Orchestrator edits them
  with user approval and records the launch command per role in `.rh/ENV.md`
  (`agents.commands.<role>`), which `rh spawn` uses exactly; the `{agent_file}`
  placeholder puts the role file into the harness's system-prompt area
  (e.g. `--system-prompt-file {agent_file}` or the harness equivalent).
- **`rh checklist`** — the Orchestrator's live checklist: every SKILL.md §0
  non-negotiable plus each phase's exit gate, checked against the project on
  disk (via `rh phase` gates), never self-reported. `--json` for agents.
  v2 adds content checks (STATUS header, PLAN `verify:` lines, DOI per
  literature entry, exactly one layout).
- **`rh doctor`** — verifies what ENV.md names: shell on PATH, `agents.split`
  valid, every `agents.commands.<role>` splittable with `{agent_file}` +
  `{prompt}`, role files present, backend binary present. Checks by name only.
- **`rh agent status`, `rh gate check`, `rh log tail`, `rh handoff`** — spawn
  records in `.rh/logs/spawns.jsonl`, machine-readable gate report, §7 log
  reader, fresh-session pack (rule 14).
- **`agents.count` budget enforcement** — `rh spawn` refuses the (count+1)th
  concurrent agent without `--force` (waiver → STATUS.md, rule 11).
- **List/content placeholders** — `{skills:list}` expands to one token per
  skill; `{agent_file_contents}` puts the role file contents inline.
- **`{agent_file}` at `rh env set` time** — missing `{agent_file}` or
  `{prompt}` in a command template is a config warning immediately, not only
  at spawn.
- **`examples/envs/{pi,claude,codex}.sh`** — the only place harness flags live.
- **`rh init` takes no project name.** It initializes the directory you run it
  in and names the project after that directory (a label only — no directory is
  created, no `--slug` flag). Rename it with `rh env set project.name=...`; the
  questionnaire may override it. `project.slug` is read as `project.name` and
  migrated on the next write.
- **`rh init` is non-destructive.** Existing `ENV.md`/`tasks.json` block init
  unless `--force`, which archives a *copy* to `.rh/.bak/<timestamp>/` first
  (originals and their environment notes stay put). `--clean` archives the whole
  `.rh/` tree — event logs and notes included — before recreating it, so nothing
  is deleted that was not archived. Backups never collide inside one second.
  `--dry-run` writes nothing. `PLAN.md` is never touched by init.
- **`rh init` questionnaire.** Few skippable questions (slug, count, backend,
  CLI, shell, split, skills, harness snippet). Defaults are read from the
  ENV.md already on disk, so Enter keeps the project's settings instead of
  resetting them; `s` really skips (the key is not written) and `Ctrl-C` ends
  the questionnaire; skipped questions become the Orchestrator's job. The
  overwrite guard runs *before* the questions, so a configured project is not
  quizzed and then refused. `--non-interactive` / `--json` skip it entirely.
- **`PLAN.md` guard.** Pre-existing `PLAN.md` is adopted, never overwritten:
  `rh` reads it and mirrors it with `rh plan import`; forced writes archive
  to `.rh/.bak/` first. `rh plan import` stays read-only for `PLAN.md`.

### Changed

- **`rh resume` now starts the session `.rh/ENV.md` describes**: command from
  `agents.commands.orchestrator`, model + thinking level from
  `agents.roles.orchestrator`, and only the `agents.skills` list loaded (fewer
  skills, smaller context). It prints the model, skills and the exact command
  before exec'ing, and `--dry-run`/`--json` return them without spawning. When
  the command template omits `{model}`, `{thinking}` or `{skills}`, `rh` warns
  that the ENV.md settings are not being honoured instead of guessing a flag.
- `rh resume`/`rh spawn` prompts list the allowed skills explicitly and point at
  `rh info <FILE>` and `rh spawn` for delegation.
- The `agents.cli` fallback survives only for projects with no command template:
  `rh resume` asks for a binary, persists it and warns that model/thinking/skills
  are not passed.

### Fixed

- **`DEFAULT_ENV` was mutated by `config.load_env()`.** `deep_merge` shared nested
  dicts with the defaults, so any `env set` on a key missing from ENV.md edited
  the process-wide defaults for everything that ran afterwards. Now deep-copied.
- **`rh init` skip wrote `"s"`.** `s` was stored as the value: `project.name="s"`,
  `agents.backend="s"`, `skills=["s"]` — an invalid config. Skip is now absent.
- **`rh init --clean` deleted without archiving** (and `--clean --force` archived
  nothing, since the removal ran first). The archive now happens before any
  deletion, covers the whole `.rh/` tree, and keeps the archives of earlier
  cleans.
- **`rh checklist` header check** missed a bold header (`phase: **6 IMPLEMENT**`)
  and claimed to verify `step:`/`updated:` while only testing `phase:`; it now
  names the missing part. Phases after the current one report `later` instead of
  counting as pending.
- **`rh doctor`** now also checks the role file for every role that has a model
  configured, not only roles with a command template.
- **`--dry-run` wrote prompt files** (`spawn-*.md`, `resume-prompt.md`). It now
  writes nothing.

- **Duplicate progress bars.** `rh status` printed the same completion twice (a
  `Progress:` line plus the bar under the phase rail) and repeated the counts in
  an openspec-style lane block, where idle tasks also rendered as `[x]`. Now:
  one rail, one progress line, then the per-phase breakdown.
- `rh tasks` printed a second bar for subtasks; the subtask count is now a line
  and each task row already carries `[done/total subtasks]`.
- `rh describe` reports the artifacts, `rh info`, and the spawn commands/
  placeholders so an agent can find them without reading the source.

## [0.1.1] — 2026-11-04

Config, orchestration and task-board cleanup driven by real-project use
(`jmcc_cepo4_gcn`).

- **`agents.skills`** config key (list): the skills every spawned agent must read
  before touching the project. Defaults to `["research-helper"]`, settable with
  `rh env set agents.skills=research-helper,crw`.
- **Built-in ASCII workflow view.** When no external ASCII renderer is installed,
  `rh workflow` renders the agent-authored `.rh/workflow.mmd` itself: nodes
  grouped by subgraph with state glyphs (done / current / gate / conditional /
  todo) plus the edge list, instead of ending in "no renderer".
- Renderer **priority list** shared by `rh workflow`: `bm` (beautiful-mermaid
  CLI, also found as `beautiful-mermaid`) first, then `mermaid-ascii`,
  `mermansi`, `mermaid2term`, `merx`, `ma`, then the built-in view. For
  `--svg`/`--png`: `bm`, `mmdr`, `mmdc`.
- `rh tasks set <id> <state>` (task **and** subtask ids); `rh add task --subtask`
  to record subtasks at creation time.
- `rh tasks` now prints every subtask with its own state, not just a count.
- `rh phase` with no argument shows the current phase, its exit gate and whether
  it is met, plus the next phase.

### Changed

- **`ENV.md` now lives at `.rh/ENV.md`**, never at the project root. A root
  `ENV.md` or a `.rh/ENV.md` symlink pointing at one is migrated automatically
  on first read/write.
- **Downloaded papers stay in `./papers/`.** The CLI no longer creates or reads
  `.rh/papers/` and never deletes a paper.
- **`rh resume` runs the agent in the terminal the command was called from**
  (`exec` in place, after printing the project path) instead of opening a new
  tmux window / herdr tab / tuios window. Spawning extra agents is the
  Orchestrator's job via `agents.backend`.
- `rh resume` refuses to start unless the resolved root has `.rh/` and a
  parseable `.rh/ENV.md`, and prints the path it is about to use.
- `rh status` reports progress only: per-phase bars with the working ids. Agent
  configuration is no longer printed (or emitted in `--json`), and task/subtask
  detail points to `rh tasks`.
- `rh workflow --tools` renders a proper table (renderer, state, binary aliases,
  install hint) instead of one unreadable line.
- `rh plan import` treats `PLAN.md` as truth: existing ids get their title,
  owner, deliverable, verify, kind, risk, timebox and dependencies refreshed
  (state and subtasks are kept), and it reports `+ added` / `~ updated` with the
  changed fields.
- Malformed `phase` values in `.rh/tasks.json` (e.g. `"6 IMPLEMENT"`) are
  normalised on load, so mixed task data no longer crashes `rh status`/`rh tasks`.
- Task dependency parsing ignores the `none` placeholder.
- `rh init` output reflects the new layout (`.rh/ENV.md`, root `papers/`, no
  `.rh/papers/`).

### Fixed

- `rh workflow` did not use an installed ASCII renderer at all when its output
  could be wide: the early "no tools" return skipped the fallback and the `bm`
  invocation used a non-existent `--padding-y` flag. Both fixed; output wider
  than the terminal falls back to the built-in view with the reason shown.
- `rh plan import` did not recognise suffixed step ids such as **`S04b`**, and
  never refreshed titles, so retired titles stayed on the board.
- `rh plan import` lost newly added steps instead of saving them.
- `rh task …` is removed; `rh tasks` is the single board command.

### Docs

- `SKILL.md` rewritten around the Orchestrator: it is always the current runner;
  ask the user how many **parallel agents** they want for planning and research;
  the two planners argue with each other and hand a finalized plan to the
  Orchestrator; the single-agent case hands the user to a fresh session at
  gate-heavy steps; spawned agents are closed when their job is done; the project
  path is verified before any agent is opened; `STATUS.md` is updated by the
  Orchestrator itself; `.rh/ENV.md` and `./papers/` locations updated.
- `README.md` / `ROADMAP.md` updated for the command and layout changes.

## [0.1.0] — 2026-11-04

First published release (`rh-cli` on PyPI; the earlier PyPI name was confusable
with `researchhelper`).

- `.rh/` workspace, config block as the single config source + `.rh/env.json`
  mirror, `rh env show|set|list`, `rh describe`, `rh init`.
- Heading-structured artifacts (`rh add note|literature|layout|gaps|problem|
  plan|status|manuscript|log|task`) and rg-first `rh search`.
- Gated phase pipeline (`rh phase`) with waivers, `rh status`, `rh tasks`,
  `rh plan import`.
- `rh workflow` viewer for the agent-authored `.rh/workflow.mmd`.
- `rh resume` / `rh -r`, `rh skill install`, bundled `research-helper` skill.
- rich-based UI with `--json` on every command.

[0.4.0]: https://github.com/hitaishi2222/research-helper/compare/v0.3.5...v0.4.0
[0.3.5]: https://github.com/hitaishi2222/research-helper/compare/v0.3.4...v0.3.5
[0.3.4]: https://github.com/hitaishi2222/research-helper/compare/v0.3.3...v0.3.4
[0.1.3]: https://github.com/hitaishi2222/research-helper/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/hitaishi2222/research-helper/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/hitaishi2222/research-helper/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/hitaishi2222/research-helper/releases/tag/v0.1.0
[0.3.2]: https://github.com/hitaishi2222/research-helper/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/hitaishi2222/research-helper/compare/v0.3.0...v0.3.1
