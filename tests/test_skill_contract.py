"""Contracts the skill and the CLI share, and the passes that carry them.

The skill is instructions; these tests hold the parts of it that can be checked
without a model: a `rh verify` pass is about bytes and goes stale, the phase-8
gate refuses a document nobody checked, every command the skill's §10 table
names exists, and a project can actually walk phases 0-9 — or be refused.
"""

import json
import re
from pathlib import Path

from rh import cli, tasks

SKILL = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "rh"
    / "skills"
    / "research-helper"
    / "SKILL.md"
)

PROBLEM = """# Problem — toy

## Purpose
Reproduce the reported RMSE so the number can be cited.

## Question
Does the model reach 0.42?

## Why it matters
The claim is the paper.

## Success criteria
- the number is registered and reproducible

## Falsifier
A rerun that gives a different RMSE.

## Constraints
- none

## Out of scope
- new models
"""

PLAN = """### S07 — fit and score
owner: researcher | deliverable: results/S07.csv
verify: `rh data check`
"""

MANUSCRIPT = """# Results

The model reached 0.42 on the held-out set.

evidence: results/S07.csv
"""


def run(argv):
    return cli.main(argv)


def payload(out):
    return json.loads(out[out.index("{") :])


def project(tmp_path, capsys):
    """A toy project whose artifacts can pass every phase gate."""
    root = str(tmp_path)
    run(["--root", root, "init"])
    (tmp_path / "PROBLEM.md").write_text(PROBLEM)
    (tmp_path / ".rh" / "ENVIRONMENT.md").write_text(
        "## Environment\n\n- rh toy\n- pytest 8\n"
    )
    (tmp_path / "LITERATURE.md").write_text(
        "## Someone 2026 — DOI: 10.1/toy\n\n- take: the metric\n"
    )
    (tmp_path / "PLAN.md").write_text(PLAN)
    (tmp_path / "STATUS.md").write_text(
        "phase: 6 IMPLEMENT | step: S07 | updated: 2026-01-01\n"
    )
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "src" / "s07.py").write_text("print('0.42')\n")
    (tmp_path / "results").mkdir(exist_ok=True)
    (tmp_path / "results" / "S07.csv").write_text("rmse\n0.42\n")
    assert (
        run(
            [
                "--root",
                root,
                "data",
                "add",
                "results/S07.csv",
                "--script",
                "src/s07.py",
                "--task",
                "S07",
            ]
        )
        == 0
    )
    capsys.readouterr()
    return root


def test_verify_records_a_pass_and_goes_stale(tmp_path, capsys):
    root = project(tmp_path, capsys)
    manuscript = tmp_path / "MANUSCRIPT.md"
    manuscript.write_text(MANUSCRIPT)

    assert run(["--root", root, "verify", "--strict"]) == 0
    stamp = json.loads((tmp_path / ".rh" / "verify.json").read_text())
    assert stamp["sha256"] and stamp["claims"] == 1
    capsys.readouterr()

    # still the same bytes: no complaint
    assert run(["--root", root, "status", "--json"]) == 0
    problems = payload(capsys.readouterr().out)["gate"]["problems"]
    assert not any("changed since" in p for p in problems), problems

    # the source moves on; the recorded pass no longer describes it
    manuscript.write_text(
        MANUSCRIPT + "\nThe fit finished on the first try.\nevidence: results/S07.csv\n"
    )
    assert run(["--root", root, "status", "--json"]) == 0
    problems = payload(capsys.readouterr().out)["gate"]["problems"]
    assert any("changed since" in p for p in problems), problems

    # a new clean run replaces the record
    assert run(["--root", root, "verify", "--strict"]) == 0
    new = json.loads((tmp_path / ".rh" / "verify.json").read_text())
    assert new["sha256"] != stamp["sha256"]
    assert new["claims"] == 2
    capsys.readouterr()
    assert run(["--root", root, "status", "--json"]) == 0
    problems = payload(capsys.readouterr().out)["gate"]["problems"]
    assert not any("changed since" in p for p in problems), problems


def test_failed_run_records_nothing(tmp_path, capsys):
    root = project(tmp_path, capsys)
    (tmp_path / "MANUSCRIPT.md").write_text(
        "The model reached 0.99 on the held-out set.\nevidence: results/S07.csv\n"
    )
    assert run(["--root", root, "verify", "--strict"]) == 1
    assert not (tmp_path / ".rh" / "verify.json").exists()


def test_advisory_run_records_no_pass(tmp_path, capsys):
    root = project(tmp_path, capsys)
    (tmp_path / "MANUSCRIPT.md").write_text("A prose claim with no evidence line.\n")
    assert run(["--root", root, "verify"]) == 0  # advisory without --strict
    assert not (tmp_path / ".rh" / "verify.json").exists()


def test_phase_nine_refuses_an_unchecked_or_stale_manuscript(tmp_path, capsys):
    root = project(tmp_path, capsys)
    assert run(["--root", root, "tasks", "phase", "8", "--force"]) == 0
    (tmp_path / "MANUSCRIPT.md").write_text(MANUSCRIPT)
    capsys.readouterr()

    # never checked: the phase-8 gate is the run itself
    assert run(["--root", root, "tasks", "phase", "9"]) == 1
    assert "recorded `rh verify --strict` pass" in capsys.readouterr().err

    # a pass on older bytes does not close the phase either
    assert run(["--root", root, "verify", "--strict"]) == 0
    (tmp_path / "MANUSCRIPT.md").write_text(
        MANUSCRIPT + "\nMore prose.\nevidence: results/S07.csv\n"
    )
    capsys.readouterr()
    assert run(["--root", root, "tasks", "phase", "9"]) == 1
    assert "changed since" in capsys.readouterr().err

    assert run(["--root", root, "verify", "--strict"]) == 0
    capsys.readouterr()
    assert run(["--root", root, "tasks", "phase", "9"]) == 0


def test_walking_the_phases_end_to_end(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    capsys.readouterr()
    (tmp_path / "PROBLEM.md").write_text(PROBLEM)
    assert run(["--root", root, "tasks", "phase", "1"]) == 0
    (tmp_path / ".rh" / "ENVIRONMENT.md").write_text("## Environment\n\n- pytest 8\n")
    assert run(["--root", root, "tasks", "phase", "2"]) == 0
    (tmp_path / "LITERATURE.md").write_text("## Someone 2026 — DOI: 10.1/toy\n")
    assert run(["--root", root, "tasks", "phase", "3"]) == 0
    (tmp_path / "PLAN.md").write_text(PLAN)
    assert run(["--root", root, "tasks", "phase", "4"]) == 0
    (tmp_path / "STATUS.md").write_text(
        "phase: 5 STATE | step: S07 | updated: 2026-01-01\n"
    )
    assert run(["--root", root, "tasks", "phase", "5"]) == 0
    assert run(["--root", root, "tasks", "phase", "6"]) == 0
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "src" / "s07.py").write_text("print('0.42')\n")
    (tmp_path / "results").mkdir(exist_ok=True)
    (tmp_path / "results" / "S07.csv").write_text("rmse\n0.42\n")
    assert (
        run(
            [
                "--root",
                root,
                "data",
                "add",
                "results/S07.csv",
                "--script",
                "src/s07.py",
                "--task",
                "S07",
            ]
        )
        == 0
    )
    for phase in range(7, 9):
        assert run(["--root", root, "tasks", "phase", str(phase)]) == 0, phase
    (tmp_path / "MANUSCRIPT.md").write_text(MANUSCRIPT)
    assert run(["--root", root, "verify", "--strict"]) == 0
    assert run(["--root", root, "tasks", "phase", "9"]) == 0
    capsys.readouterr()
    assert run(["--root", root, "status", "--json"]) == 0
    data = payload(capsys.readouterr().out)
    assert data["phase"] == 9
    assert not [p for p in data["gate"]["problems"] if "rule 7" in p], data["gate"]


def test_every_skill_command_exists():
    text = SKILL.read_text(encoding="utf-8")
    table = text[text.index("## 10. The `rh` CLI") :]
    named = set(re.findall(r"`rh\s+([a-z][a-z-]*)", table))
    known = {c.name for c in cli.app.registered_commands}
    known |= {g.name for g in cli.app.registered_groups}
    assert named, "the §10 table names no commands"
    assert named <= known, (
        f"skill names commands the CLI does not have: {named - known}"
    )


def test_phase_gate_text_names_the_new_gates():
    assert "numbered concern" in tasks.phase_exit(7)
    assert "current bytes" in tasks.phase_exit(8)
