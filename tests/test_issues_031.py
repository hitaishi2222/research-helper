"""Fixes for the 0.3.1 issue batch and the genuine rh defects in `rh learn`."""

import json
from pathlib import Path

import pytest

from rh import agents, cli, data, kweb, tasks


def run(argv):
    return cli.main(argv)


def payload(out, opener="{"):
    return json.loads(out[out.index(opener) :])


@pytest.fixture
def project(tmp_path, capsys):
    root = str(tmp_path)
    assert run(["--root", root, "init", "--non-interactive"]) == 0
    capsys.readouterr()
    return root


# -- board: a parent cannot be complete while a subtask is open -------------


def test_parent_task_refuses_complete_with_unfinished_subtasks(
    project, tmp_path, capsys
):
    run(
        [
            "--root",
            project,
            "add",
            "task",
            "parent",
            "--id",
            "S01",
            "--subtask",
            "one",
            "--subtask",
            "two",
        ]
    )
    capsys.readouterr()
    assert run(["--root", project, "tasks", "set", "S01", "complete"]) == 1
    assert "unfinished subtasks" in capsys.readouterr().err
    store = tasks.TaskStore(tmp_path)
    item = store.get("S01")
    assert item is not None and item["state"] == "idle"
    # resolving every subtask (complete or cancelled) unlocks the parent
    assert run(["--root", project, "tasks", "set", "S01.1", "complete"]) == 0
    assert run(["--root", project, "tasks", "set", "S01.2", "cancelled"]) == 0
    capsys.readouterr()
    assert run(["--root", project, "tasks", "set", "S01", "complete"]) == 0
    item = store.get("S01")
    assert item is not None and item["state"] == "complete"


def test_legacy_complete_parent_with_idle_subtasks_is_not_done(
    project, tmp_path, capsys
):
    run(["--root", project, "add", "task", "parent", "--id", "S01", "--subtask", "one"])
    capsys.readouterr()
    board = tmp_path / ".rh" / "tasks.json"
    doc = json.loads(board.read_text())
    doc["tasks"][0]["state"] = "complete"  # legacy bad data: parent ticked, child idle
    board.write_text(json.dumps(doc))
    assert run(["--root", project, "tasks", "--json"]) == 0
    data_ = payload(capsys.readouterr().out)
    assert data_["summary"]["complete"] == 0
    assert data_["summary"]["pct"] == 0
    assert data_["groups"]["complete"] == []
    # effective state filters are consistent too
    assert run(["--root", project, "tasks", "--state", "complete", "--json"]) == 0
    assert payload(capsys.readouterr().out)["tasks"] == []
    assert run(["--root", project, "tasks", "set", "S01", "complete"]) == 1


# -- verify: rounding, citations, binary evidence, layout, captions, hyphens -


def _register(root: Path, result: str, content: str = "gain\n0.42\n") -> None:
    (root / "src").mkdir(exist_ok=True)
    (root / "results").mkdir(exist_ok=True)
    (root / "src" / "make.py").write_text("print('x')\n")
    (root / "results" / result).write_text(content)
    assert (
        run(
            [
                "--root",
                str(root),
                "data",
                "add",
                f"results/{result}",
                "--script",
                "src/make.py",
            ]
        )
        == 0
    )


def test_verify_accepts_rounded_printed_numbers_but_not_rounded_integers(
    project, tmp_path, capsys
):
    _register(tmp_path, "S01.csv", "value\n1.7052995674159646\n600.355\n0.42\n")
    (tmp_path / ".rh" / "MANUSCRIPT.md").write_text(
        "## Results\n\nThe gain was 1.71.\nevidence: results/S01.csv\n"
    )
    capsys.readouterr()
    assert run(["--root", project, "verify", "--strict"]) == 0
    # an integer stays exact: 600 does not match 600.355
    (tmp_path / ".rh" / "MANUSCRIPT.md").write_text(
        "## Results\n\nThe width was 600.\nevidence: results/S01.csv\n"
    )
    capsys.readouterr()
    assert run(["--root", project, "verify", "--strict"]) == 1
    assert "600" in capsys.readouterr().out


def test_verify_exempts_figure_citations_and_hyphenated_numbers(
    project, tmp_path, capsys
):
    _register(tmp_path, "S01.csv", "gain\n0.42\nfactor\n1.5\n")
    (tmp_path / ".rh" / "MANUSCRIPT.md").write_text(
        "## Results\n\nThe factor-1.5 gain is 0.42 (Fig. 6).\nevidence: results/S01.csv\n"
    )
    capsys.readouterr()
    assert run(["--root", project, "verify", "--strict", "--json"]) == 0
    data_ = payload(capsys.readouterr().out)
    assert data_["ok"] is True


def test_verify_ignores_binary_bytes_as_numbers(project, tmp_path, capsys):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "fig.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00 0.42 6")
    (tmp_path / ".rh" / "MANUSCRIPT.md").write_text(
        "## Results\n\nThe gain was 0.42.\nevidence: docs/fig.png\n"
    )
    capsys.readouterr()
    assert run(["--root", project, "verify", "--json"]) == 1
    types = [f["type"] for f in payload(capsys.readouterr().out)["findings"]]
    assert "unmatched-number" in types


def test_verify_ignores_typst_layout_tokens(project, tmp_path, capsys):
    _register(tmp_path, "S01.csv", "gain\n0.42\n")
    run(["--root", project, "env", "set", "project.manuscript=typst"])
    (tmp_path / ".rh" / "MANUSCRIPT.typ").write_text(
        "= Results\n\nThe gain was 0.42. // evidence: results/S01.csv\n\n"
        "#show heading: it => [\n  text(size: 10.5pt)\n]\n\n"
        "#v(-0.35em)\n"
    )
    capsys.readouterr()
    assert run(["--root", project, "verify", "--strict", "--json"]) == 0
    assert payload(capsys.readouterr().out)["ok"] is True


def test_verify_checks_a_typst_caption_when_it_has_evidence(project, tmp_path, capsys):
    _register(tmp_path, "S01.csv", "gain,power\n0.42,12\n")
    run(["--root", project, "env", "set", "project.manuscript=typst"])
    source = tmp_path / ".rh" / "MANUSCRIPT.typ"
    source.write_text(
        '= Results\n\n#figure(image("fig.svg"), caption: [Gain 0.42 at 12 mW]) '
        "// evidence: results/S01.csv\n"
    )
    capsys.readouterr()
    assert run(["--root", project, "verify", "--strict", "--json"]) == 0
    source.write_text(source.read_text().replace("0.42", "0.99"))
    capsys.readouterr()
    assert run(["--root", project, "verify", "--json"]) == 1
    finding = next(
        f
        for f in payload(capsys.readouterr().out)["findings"]
        if f["type"] == "unmatched-number"
    )
    assert finding["number"] == "0.99"


# -- data: reattest keeps metadata, drop tolerates a missing file ------------


def test_data_reattest_keeps_task_sources_and_note(project, tmp_path, capsys):
    _register(tmp_path, "S01.csv", "x\n1\n")
    (tmp_path / "data.csv").write_text("x\n1\n")
    capsys.readouterr()
    assert (
        run(
            [
                "--root",
                project,
                "data",
                "add",
                "results/S01.csv",
                "--script",
                "src/make.py",
                "--from",
                "data.csv",
                "--note",
                "kept note",
                "--task",
                "S01",
            ]
        )
        == 0
    )
    (tmp_path / "src" / "make.py").write_text("print('x')\nassert True\n")
    capsys.readouterr()
    assert (
        run(
            [
                "--root",
                project,
                "data",
                "add",
                "results/S01.csv",
                "--script",
                "src/make.py",
                "--reattest",
                "--reason",
                "assert added",
            ]
        )
        == 0
    )
    entry = data.DataStore(tmp_path).load()["entries"][0]
    assert entry["sources"] == ["data.csv"]
    assert entry["note"] == "kept note"
    assert entry["task"] == "S01"


def test_data_drop_retires_a_registered_result_already_missing(
    project, tmp_path, capsys
):
    _register(tmp_path, "S01.csv", "x\n1\n")
    (tmp_path / "results" / "S01.csv").unlink()
    capsys.readouterr()
    assert (
        run(
            [
                "--root",
                project,
                "data",
                "drop",
                "results/S01.csv",
                "--reason",
                "withdrawn",
            ]
        )
        == 0
    )
    entry = data.DataStore(tmp_path).load()["entries"][0]
    assert entry["state"] == "superseded"
    assert entry["superseded"]["reason"] == "withdrawn"
    assert entry["superseded"]["archive"] == ""
    assert run(["--root", project, "data", "check"]) == 0


# -- spawn: keep a real deliverable on --task --------------------------------


def test_spawn_task_keeps_a_result_deliverable(project, tmp_path, capsys):
    run(
        ["--root", project, "env", "set", "agents.commands.reviewer=true {prompt_file}"]
    )
    run(
        [
            "--root",
            project,
            "add",
            "task",
            "measure",
            "--id",
            "S01",
            "--owner",
            "reviewer",
            "--deliverable",
            "results/S01.csv",
        ]
    )
    capsys.readouterr()
    assert run(["--root", project, "spawn", "reviewer", "--task", "S01", "--json"]) == 0
    task = tasks.TaskStore(tmp_path).get("S01")
    assert task is not None
    assert task["deliverable"] == "results/S01.csv"


# -- CLI: a bad option value names the flag on stderr ------------------------


def test_bad_option_value_names_the_flag_on_stderr(project, capsys):
    capsys.readouterr()
    assert run(["--root", project, "add", "task", "x", "--kind", "review"]) == 2
    captured = capsys.readouterr()
    assert "Invalid value for --kind" in captured.err
    assert "review" in captured.err and "build" in captured.err


# -- refresh-clauses: a tailored section is never duplicated -----------------


def test_refresh_clauses_does_not_duplicate_a_tailored_section():
    text = agents.default_content("critique")
    text = text.replace(
        "Rules carried into every session:",
        "Rules carried into every session (rh 0.2.8):",
    )
    # a heavily tailored file deleted the generic launch/Tailor boilerplate
    cut = text.index("The launch command for this role")
    text = text[:cut].rstrip() + "\n- our own project rule: keep me\n"
    text = text.replace(agents.CONTRACT_MARK, "contract: rh 0.2.8")
    new, added = agents.refresh_clauses(text, "critique")
    assert new.count("Rules carried into every session") == 1
    assert new.count("How you finish") == 1
    assert "Tailor for this project" not in new
    assert "- our own project rule: keep me" in new
    assert added == [f"contract: rh {agents.__version__} (was contract: rh 0.2.8)"]
    assert agents.refresh_clauses(new, "critique")[1] == []


# -- phase gate: a verified deliverable closes phase 8 for preflight ---------


def test_preflight_closes_artifacts_behind_once_phase8_is_verified(
    project, tmp_path, capsys
):
    rh = tmp_path / ".rh"
    (tmp_path / "PROBLEM.md").write_text("# Problem\n\n## Purpose\nx\n")
    (rh / "ENVIRONMENT.md").write_text("## Environment\n- python 3.13\n")
    (tmp_path / "LITERATURE.md").write_text("## Papers\n- x\n")
    (tmp_path / "PLAN.md").write_text("# Plan\n\n### S01 thing\nverify: `pytest -q`\n")
    (rh / "STATUS.md").write_text(
        "# Status\nphase: 8 DELIVERABLE | step: S01 | updated: 2026-01-01\n"
        "blockers: none\nwaivers:\n- none\nhistory:\n- 2026-01-01 S01 done\n"
    )
    tasks.TaskStore(tmp_path).set_phase(8)
    _register(tmp_path, "S01.csv", "gain\n0.42\n")
    (tmp_path / ".rh" / "MANUSCRIPT.md").write_text(
        "## Results\n\nThe gain was 0.42.\nevidence: results/S01.csv\n"
    )
    capsys.readouterr()
    assert run(["--root", project, "verify", "--strict"]) == 0
    capsys.readouterr()
    assert run(["--root", project, "preflight", "--json"]) == 0
    data_ = payload(capsys.readouterr().out)
    assert data_["sources"]["artifacts"]["phase"] == 8
    assert not [f for f in data_["findings"] if f["id"] == "artifacts-behind"]


# -- database UI --------------------------------------------------------------


def test_knowledge_ui_has_the_improved_views():
    for needle in (
        'id="topics"',
        'id="tabs"',
        'id="stats"',
        'id="toasts"',
        'class="tablewrap"',
        'id="peek"',
        "Show retired",
    ):
        assert needle in kweb.INDEX, needle
