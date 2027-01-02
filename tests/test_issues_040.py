"""The 0.4.0 issue batch from `rh learn`: clause refresh, verify evidence, living datasheets, handoff ids."""

import json

from rh import agents, cli


def run(argv):
    return cli.main(argv)


def payload(out, opener="{"):
    return json.loads(out[out.index(opener) :])


def init(root, capsys):
    assert run(["--root", root, "init", "--non-interactive"]) == 0
    capsys.readouterr()


def _register(root, result, script, *sources):
    argv = [
        "--root",
        str(root),
        "data",
        "add",
        result,
        "--script",
        script,
    ]
    for source in sources:
        argv += ["--from", source]
    assert run(argv) == 0


# -- refresh-clauses (knowledge DB mistake rh-cli#61) -------------


def test_refresh_clauses_preserves_new_section_blank_lines_and_rewordings():
    scaffold = agents.default_content("graphiker")
    start = scaffold.index("Draw.io diagrams")
    end = scaffold.index("The workflow chart")
    old = scaffold[:start] + scaffold[end:]  # pre-Draw.io tailored file
    old = old.replace(
        '- Label every node with the work in plain words: a verb and its object ("Fit the\n'
        'dispersion curve", "Screen 200 cells", "Ask the user to approve the plan"). A\n'
        'task id is a small secondary tag at most ("Fit the dispersion curve · S07"); an\n'
        'id alone ("S02", "G01") is never a label.',
        "- Label every node as an action and its object in this project's words\n"
        '  (for example "Solve the grating" or "Check the data registry").',
    )
    old = old.replace(
        "this file into the harness's system-prompt area with {agent_file} (or\n"
        "inlines its contents with {agent_file_contents}). If the command has neither\n"
        "slot, say so — the role file is not being read.",
        "this file into the harness's system-prompt area with {agent_file}. If the\n"
        "command has no {agent_file} slot, say so — the role file is not being read.",
    )
    old = old.replace(agents.CONTRACT_MARK, "contract: rh 0.3.1")

    new, added = agents.refresh_clauses(old, "graphiker")

    assert new.count("Draw.io diagrams") == 1
    # The new section keeps its own paragraph/list spacing.
    assert "\n\nDraw.io diagrams" in new
    assert "house guess:\n\nWhen the picture" in new
    assert "pre-output checklist:\n\n- Resolve the effective style guide" in new
    # A reworded multi-line bullet is kept, not appended in the scaffold's words.
    assert "Label every node as an action and its object" in new
    assert "id alone" not in new
    # A reworded paragraph does not re-emit the scaffold's extra lines as orphans.
    assert "inlines its contents with {agent_file_contents}" not in new
    assert (
        "this file into the harness's system-prompt area with {agent_file}. If the"
        in new
    )
    assert agents.CONTRACT_MARK in new
    assert added[0].startswith("contract: rh ")
    assert agents.refresh_clauses(new, "graphiker")[1] == []


# -- verify: embedded numbers + Typst structural cells (rh-verify#108, #53) --


def test_verify_matches_numbers_embedded_in_identifiers(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "ref.txt").write_text(
        "ensemble_at_0.5893um\nn589\neq38\nS189\n"
    )
    (tmp_path / ".rh" / "MANUSCRIPT.md").write_text(
        "## Results\n\nThe index is 0.5893 at 589.\nevidence: docs/ref.txt\n"
    )
    capsys.readouterr()
    assert run(["--root", root, "verify", "--strict", "--json"]) == 0
    # A task-style id is not evidence for an integer claim.
    (tmp_path / ".rh" / "MANUSCRIPT.md").write_text(
        "## Results\n\nThe count is 189.\nevidence: docs/ref.txt\n"
    )
    capsys.readouterr()
    assert run(["--root", root, "verify", "--json"]) == 1
    findings = payload(capsys.readouterr().out)["findings"]
    assert any(
        f["type"] == "unmatched-number" and f["number"] == "189" for f in findings
    )


def test_verify_checks_typst_table_cells_with_an_evidence_line(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "src" / "make.py").write_text("print(1)\n")
    (tmp_path / "results" / "S01.csv").write_text("metric,value\nGain,0.42\nPower,12\n")
    _register(root, "results/S01.csv", "src/make.py")
    run(["--root", root, "env", "set", "project.manuscript=typst"])
    source = tmp_path / ".rh" / "MANUSCRIPT.typ"
    source.write_text(
        "= Results\n\n"
        "#table(\n"
        "  columns: 2,\n"
        "  [Gain], [0.42],\n"
        "  [Power], [12],\n"
        ") // evidence: results/S01.csv\n"
    )
    capsys.readouterr()
    assert run(["--root", root, "verify", "--strict", "--json"]) == 0
    source.write_text(source.read_text().replace("0.42", "0.99"))
    capsys.readouterr()
    assert run(["--root", root, "verify", "--json"]) == 1
    findings = payload(capsys.readouterr().out)["findings"]
    assert any(
        f["type"] == "unmatched-number" and f["number"] == "0.99" for f in findings
    )


# -- data: a living artifact is never a datasheet (rh-data-registry#17) ------


def test_data_add_refuses_a_living_artifact_as_datasheet(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "src" / "make.py").write_text("print(1)\n")
    (tmp_path / "results" / "S01.csv").write_text("x\n1\n")
    (tmp_path / ".rh" / "LITERATURE.md").write_text("## Papers\n\n- one\n")
    capsys.readouterr()
    assert (
        run(
            [
                "--root",
                root,
                "data",
                "add",
                "results/S01.csv",
                "--script",
                "src/make.py",
                "--from",
                ".rh/LITERATURE.md",
            ]
        )
        == 1
    )
    out = capsys.readouterr()
    assert "living artifact" in (out.out + out.err)
    assert not (tmp_path / ".rh" / "data.json").exists()


# -- handoff names a task that is not on the board (research-loop#39) --------


def test_handoff_flags_task_ids_missing_from_the_board(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    run(["--root", root, "add", "task", "real step", "--id", "S01"])
    (tmp_path / ".rh" / "HANDOFF.md").write_text(
        "# Handoff\n\n- run S01 first, then S172 (not created yet)\n"
    )
    capsys.readouterr()
    assert run(["--root", root, "handoff", "--json"]) == 0
    data = payload(capsys.readouterr().out)
    assert data["unknown_task_ids"] == ["S172"]
    capsys.readouterr()
    assert run(["--root", root, "handoff"]) == 0
    assert "S172" in capsys.readouterr().out


# -- data check flags entries with no --from datasheet (rh-data-registry#54)


def test_data_check_warns_when_a_result_has_no_datasheet(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "src" / "make.py").write_text("print(1)\n")
    (tmp_path / "results" / "S01.csv").write_text("x\n1\n")
    _register(root, "results/S01.csv", "src/make.py")
    capsys.readouterr()
    assert run(["--root", root, "data", "check", "--json"]) == 0
    report = payload(capsys.readouterr().out)
    assert report["ok"] is True and report["clean"] is True
    assert len(report["warnings"]) == 1 and "S01.csv" in report["warnings"][0]
    capsys.readouterr()
    assert run(["--root", root, "data", "check"]) == 0
    assert "no datasheet linked" in capsys.readouterr().out
