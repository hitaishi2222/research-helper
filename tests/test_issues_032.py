"""Fixes for the 0.3.2 issue batch — paths, Graphiker drawio guidance, UI, CLI defects."""

import json

from rh import agents, artifacts, checklist, cli, data, kweb, paths, verify


def run(argv):
    return cli.main(argv)


def payload(out, opener="{"):
    return json.loads(out[out.index(opener) :])


def init(root, capsys):
    assert run(["--root", root, "init", "--non-interactive"]) == 0
    capsys.readouterr()


# -- path preference: .rh/ for artifact markdown, root for project dirs -------


def test_init_layout_and_artifact_locations(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    for name in (
        "CHECKLIST.md",
        "GAPS.md",
        "ISSUES.md",
        "MANUSCRIPT.md",
        "PROBLEM.md",
        "PLAN.md",
        "STATUS.md",
        "ENVIRONMENT.md",
        "HANDOFF.md",
        "LITERATURE.md",
        "OUTPUT_LAYOUT.md",
    ):
        assert paths.artifact_path(tmp_path, name) == tmp_path / ".rh" / name
    assert (tmp_path / "src").is_dir()
    assert (tmp_path / "results").is_dir()
    assert (tmp_path / "papers").is_dir()
    assert (tmp_path / ".rh" / "data").is_dir()
    for spec in artifacts.ARTIFACTS.values():
        if spec["location"].startswith(".rh/"):
            continue
        if spec is artifacts.ARTIFACTS["DELIVERABLE"]:
            assert ".rh/" in spec["location"]
        else:
            assert spec["location"].startswith(".rh/"), spec["location"]

    assert run(["--root", root, "info", "PROBLEM.md", "--json"]) == 0
    info = payload(capsys.readouterr().out, "{")
    assert info["path"] == str(tmp_path / ".rh" / "PROBLEM.md")
    assert info["location"] == ".rh/PROBLEM.md"
    assert run(["--root", root, "info", "ISSUES.md", "--json"]) == 0
    assert payload(capsys.readouterr().out, "{")["location"] == ".rh/ISSUES.md"


def test_add_writes_through_a_legacy_root_copy_into_dot_rh(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    (tmp_path / "LITERATURE.md").write_text("## Old paper\n\nDOI: 10.1/old\n")
    assert run(["--root", root, "add", "literature", "New paper", "-m", "take: x"]) == 0
    capsys.readouterr()
    assert (tmp_path / ".rh" / "LITERATURE.md").is_file()
    text = (tmp_path / ".rh" / "LITERATURE.md").read_text()
    assert "Old paper" in text and "New paper" in text


def test_deliverable_path_with_a_directory_stays_at_root(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    run(["--root", root, "env", "set", "project.deliverable=other"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "project.deliverable_file=manuscript/main.typ",
            "project.manuscript=typst",
        ]
    )
    (tmp_path / "manuscript").mkdir()
    (tmp_path / "manuscript" / "main.typ").write_text("= Hi\n")
    path, fmt = verify.candidate(tmp_path)
    assert path == tmp_path / "manuscript" / "main.typ" and fmt == "typst"


# -- Graphiker follows drawio-design's style guide and type examples ----------


def test_graphiker_follows_drawio_design_style_guide_and_budgets():
    text = agents.default_content("graphiker")
    for needle in (
        "drawio-design",
        ".diagram-design",
        "style guide",
        "visual type",
        "worked",
        "scripts/ddio.py",
        "check_drawio.py",
        "scripts/export.py",
        "9 nodes",
        "12 arrows",
    ):
        assert needle in text, needle
    assert "roughly 15 nodes" not in text


# -- checklist G2/G3/G4 -------------------------------------------------------


def test_checklist_unregistered_results_are_summarized(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    for i in range(12):
        (tmp_path / "results" / f"long_unregistered_result_{i:02d}.csv").write_text(
            "x\n1\n"
        )
    data = checklist.build_checklist(tmp_path)
    item = {i["id"]: i for i in data["items"]}["setup-data"]
    assert "12 unregistered result(s)" in item["detail"]
    assert "rh data check" in item["detail"]
    assert "long_unregistered_result_00" not in item["detail"]
    assert len(item["detail"]) < 400


def test_checklist_reads_rh_version_from_prose_and_takes_the_newest(tmp_path, capsys):
    from rh import __version__

    root = str(tmp_path)
    init(root, capsys)
    (tmp_path / ".rh" / "ENVIRONMENT.md").write_text(
        "## Environment\n\n**CLI:** rh 0.0.1 (old)\n\n"
        f"2026-01-01: upgraded to **rh {__version__}**\n"
    )
    by_id = {i["id"]: i for i in checklist.build_checklist(tmp_path)["items"]}
    assert by_id["setup-rh-version"]["status"] == "ok"
    # a bare prose mention works too (and rh-cli is the distribution name)
    (tmp_path / ".rh" / "ENVIRONMENT.md").write_text(
        "## Environment\n\nThe project runs with rh-cli v0.0.2."
    )
    by_id = {i["id"]: i for i in checklist.build_checklist(tmp_path)["items"]}
    assert by_id["setup-rh-version"]["status"] == "pending"
    assert "recorded rh 0.0.2" in by_id["setup-rh-version"]["detail"]


def test_checklist_history_catches_dated_headings_above_a_legacy_section(
    tmp_path, capsys
):
    root = str(tmp_path)
    init(root, capsys)
    (tmp_path / ".rh" / "tasks.json").write_text(
        json.dumps({"version": 1, "project_name": "", "current_phase": 5, "tasks": []})
    )
    dated = "".join(f"## 2026-01-{i:02d} — step done\n\nbody\n\n" for i in range(1, 12))
    status = tmp_path / ".rh" / "STATUS.md"
    status.write_text(
        "phase: 5 STATE | step: S01 | updated: 2026-01-01\n"
        "history:\n- 2026-01-01 S01 done\n\n" + dated
    )
    by_id = {i["id"]: i for i in checklist.build_checklist(tmp_path)["items"]}
    item = by_id["content-status-history"]
    assert item["status"] == "pending" and "11 entries" in item["detail"]
    # exactly ten dated entries are ok
    status.write_text(
        "phase: 5 STATE | step: S01 | updated: 2026-01-01\n"
        + "".join(f"## 2026-01-{i:02d} — step done\n" for i in range(1, 11))
    )
    by_id = {i["id"]: i for i in checklist.build_checklist(tmp_path)["items"]}
    assert by_id["content-status-history"]["status"] == "ok"


# -- verify stamp G6, data check codes G7, preflight 79/80, phase 73, tasks 57


def test_verify_does_not_retime_an_unchanged_pass(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "results").mkdir(exist_ok=True)
    (tmp_path / "src" / "m.py").write_text("print(1)\n")
    (tmp_path / "results" / "S01.csv").write_text("gain\n0.42\n")
    run(["--root", root, "data", "add", "results/S01.csv", "--script", "src/m.py"])
    source = tmp_path / ".rh" / "MANUSCRIPT.md"
    source.write_text("## Results\n\nGain 0.42.\nevidence: results/S01.csv\n")
    capsys.readouterr()
    assert run(["--root", root, "verify", "--strict"]) == 0
    stamp = tmp_path / ".rh" / "verify.json"
    before_text = stamp.read_text()
    before_mtime = stamp.stat().st_mtime_ns
    assert run(["--root", root, "verify", "--strict"]) == 0
    assert stamp.read_text() == before_text
    assert stamp.stat().st_mtime_ns == before_mtime
    # editing the source does re-time the new pass
    source.write_text("## Results\n\nGain 0.42 proven.\nevidence: results/S01.csv\n")
    assert run(["--root", root, "verify", "--strict"]) == 0
    assert stamp.read_text() != before_text


def test_data_check_separates_broken_from_unregistered_by_exit_code(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "results").mkdir(exist_ok=True)
    (tmp_path / "src" / "m.py").write_text("print(1)\n")
    (tmp_path / "results" / "S01.csv").write_text("gain\n0.42\n")
    run(["--root", root, "data", "add", "results/S01.csv", "--script", "src/m.py"])
    (tmp_path / "results" / "S02.csv").write_text("x\n1\n")
    capsys.readouterr()
    assert run(["--root", root, "data", "check", "--json"]) == 2
    report = payload(capsys.readouterr().out, "{")
    assert report["blocking"] is False and report["exit_code"] == 2
    # a broken link is the blocking severity
    (tmp_path / "results" / "S01.csv").write_text("gain\n0.99\n")
    assert run(["--root", root, "data", "check", "--json"]) == 1
    report = payload(capsys.readouterr().out, "{")
    assert report["blocking"] is True and report["exit_code"] == 1


def test_preflight_splits_plus_joined_deliverables(tmp_path, capsys):
    assert cli.preflight_mod.deliverable_paths("a.csv + b.png") == ["a.csv", "b.png"]
    root = str(tmp_path)
    init(root, capsys)
    (tmp_path / "results").mkdir(exist_ok=True)
    (tmp_path / "results" / "a.csv").write_text("x\n")
    (tmp_path / "results" / "b.png").write_text("y\n")
    run(
        [
            "--root",
            root,
            "add",
            "task",
            "both",
            "--id",
            "S01",
            "--deliverable",
            "results/a.csv + results/b.png",
        ]
    )
    assert run(["--root", root, "tasks", "set", "S01", "complete"]) == 0
    capsys.readouterr()
    run(["--root", root, "preflight", "--json"])
    findings = payload(capsys.readouterr().out, "{")["findings"]
    assert not [f for f in findings if f["id"].startswith("deliverable-missing")]


def test_entering_next_phase_does_not_warn_about_leaving_current(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    tasks_path = tmp_path / ".rh" / "tasks.json"
    tasks_path.write_text(
        json.dumps({"version": 1, "project_name": "", "current_phase": 6, "tasks": []})
    )
    capsys.readouterr()
    assert run(["--root", root, "tasks", "phase", "7"]) == 0
    err = capsys.readouterr().err
    assert "skipping ahead" not in err
    # jumping over phases still warns (7 -> 9 skips 8)
    assert run(["--root", root, "tasks", "phase", "9"]) == 0
    assert "skipping ahead" in capsys.readouterr().err


def test_tasks_set_can_move_a_task_to_another_phase(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    run(["--root", root, "add", "task", "x", "--id", "S01", "--phase", "9"])
    assert run(["--root", root, "tasks", "set", "S01", "--phase", "6"]) == 0
    task = cli.tasks_mod.TaskStore(tmp_path).get("S01")
    assert task is not None
    assert task["phase"] == 6 and task["phase_name"] == "6 IMPLEMENT"
    assert run(["--root", root, "tasks", "set", "S01", "--phase", "12"]) == 1


def test_data_save_is_atomic_and_leaves_no_temp_file(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    store = data.DataStore(tmp_path)
    store.save({"version": 1, "entries": []})
    assert store.load() == {"version": 1, "entries": []}
    assert not list((tmp_path / ".rh").glob(".*.tmp"))


# -- UI additions -------------------------------------------------------------


def test_knowledge_ui_has_sort_filter_and_keyboard_views():
    for needle in (
        'id="sort"',
        'class="topicfilter"',
        "function sortRows",
        "function marked",
        'id="peekedit"',
        "j</kbd>",
    ):
        assert needle in kweb.INDEX, needle


# -- new: verify file list / Typst include expansion --------------------------


def _toy_result(root, capsys, value="0.42"):
    (root / "src").mkdir(exist_ok=True)
    (root / "results").mkdir(exist_ok=True)
    (root / "src" / "make.py").write_text("print('x')\n")
    (root / "results" / "S01.csv").write_text(f"gain\n{value}\n")
    assert (
        run(
            [
                "--root",
                str(root),
                "data",
                "add",
                "results/S01.csv",
                "--script",
                "src/make.py",
            ]
        )
        == 0
    )
    capsys.readouterr()


def test_verify_expands_typst_includes_and_stales_on_changes(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    _toy_result(tmp_path, capsys)
    assert run(["--root", root, "env", "set", "project.manuscript=typst"]) == 0
    main = tmp_path / ".rh" / "MANUSCRIPT.typ"
    appendix = tmp_path / ".rh" / "appendix.typ"
    main.write_text(
        "= Main\n\nMain prose 0.42. // evidence: results/S01.csv\n\n"
        '#include "appendix.typ"\n'
    )
    appendix.write_text("= Appendix\n\nSupplement 0.99. // evidence: results/S01.csv\n")
    capsys.readouterr()
    assert run(["--root", root, "verify", "--strict", "--json"]) == 1
    data = payload(capsys.readouterr().out, "{")
    assert data["sources"] == [".rh/MANUSCRIPT.typ", ".rh/appendix.typ"]
    bad = next(f for f in data["findings"] if f["type"] == "unmatched-number")
    assert bad["number"] == "0.99" and bad["file"] == ".rh/appendix.typ"

    appendix.write_text("= Appendix\n\nSupplement 0.42. // evidence: results/S01.csv\n")
    capsys.readouterr()
    assert run(["--root", root, "verify", "--strict", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["claims"] == 2 and len(data["files"]) == 2
    stamp = json.loads((tmp_path / ".rh" / "verify.json").read_text())
    assert len(stamp["files"]) == 2

    # editing an included file makes the recorded pass stale
    appendix.write_text(
        "= Appendix\n\nSupplement 0.42 revised. // evidence: results/S01.csv\n"
    )
    assert verify.stale_files(tmp_path)
    assert any(".rh/appendix.typ" in str(p) for p in verify.stale_files(tmp_path))
    assert run(["--root", root, "tasks", "phase", "8", "--force"]) == 0
    capsys.readouterr()
    assert run(["--root", root, "verify", "--strict", "--json"]) == 0
    capsys.readouterr()
    assert run(["--root", root, "tasks", "phase", "9", "--json"]) == 0


def test_verify_takes_an_explicit_file_list_and_globs(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    _toy_result(tmp_path, capsys)
    draft = tmp_path / "draft"
    draft.mkdir()
    (draft / "main.typ").write_text(
        "= Main\n\nValue 0.42. // evidence: results/S01.csv\n"
    )
    (draft / "supp.typ").write_text(
        '= Supp\n\n#figure(image("x.pdf"), caption: [Value 0.42]) '
        "// evidence: results/S01.csv\n"
    )
    capsys.readouterr()
    assert (
        run(
            [
                "--root",
                root,
                "verify",
                "--strict",
                "--json",
                str(draft / "main.typ"),
                str(draft / "supp.typ"),
            ]
        )
        == 0
    )
    data = payload(capsys.readouterr().out, "{")
    assert data["claims"] == 2 and len(data["sources"]) == 2
    # shell-independent glob syntax
    assert run(["--root", root, "verify", "--strict", "draft/*.typ"]) == 0
    capsys.readouterr()
    # one bad file in the list fails the run
    (draft / "supp.typ").write_text(
        "= Supp\n\nValue 0.99. // evidence: results/S01.csv\n"
    )
    capsys.readouterr()
    assert run(["--root", root, "verify", "--strict", "draft/*.typ"]) == 1
    assert "0.99" in capsys.readouterr().out


# -- new: batch data registration + streaming check ---------------------------


def test_data_add_many_uses_one_save_and_reports_bad_rows(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "results").mkdir(exist_ok=True)
    (tmp_path / "src" / "gen.py").write_text("print(1)\n")
    items = []
    for i in range(5):
        (tmp_path / "results" / f"R{i}.csv").write_text(f"x\n{i}\n")
        items.append({"result": f"results/R{i}.csv", "script": "src/gen.py"})
    items.append({"result": "results/missing.csv", "script": "src/gen.py"})

    from rh import data as data_mod

    store = data_mod.DataStore(tmp_path)
    saves = {"n": 0}
    real_save = store.save

    def counted(data):
        saves["n"] += 1
        real_save(data)

    store.save = counted
    report = store.add_many(items)
    assert saves["n"] == 1
    assert report["ok"] is False
    assert len(report["added"]) == 5 and len(report["errors"]) == 1
    assert "missing.csv" in report["errors"][0]["error"]
    assert len(data_mod.DataStore(tmp_path).load()["entries"]) == 5


def test_data_add_batch_cli_manifest_formats(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "results").mkdir(exist_ok=True)
    (tmp_path / "src" / "gen.py").write_text("print(1)\n")
    (tmp_path / "in.csv").write_text("x\n1\n")
    for name in ("A.csv", "B.csv"):
        (tmp_path / "results" / name).write_text("x\n1\n")
    manifest = tmp_path / "batch.jsonl"
    manifest.write_text(
        '{"result": "results/A.csv", "script": "src/gen.py", "from": ["in.csv"], "task": "S01"}\n'
        '{"result": "results/B.csv", "script": "src/gen.py"}\n'
    )
    capsys.readouterr()
    assert (
        run(
            [
                "--root",
                root,
                "data",
                "add",
                "--batch",
                "batch.jsonl",
                "--json",
            ]
        )
        == 0
    )
    report = payload(capsys.readouterr().out, "{")
    assert report["count"] == 2 and len(report["added"]) == 2

    # CSV manifest with ;-separated sources and a bad row: valid row still lands
    (tmp_path / "results" / "C.csv").write_text("x\n1\n")
    (tmp_path / "batch.csv").write_text(
        "result,script,sources\n"
        "results/C.csv,src/gen.py,in.csv\n"
        "results/Nope.csv,src/gen.py,\n"
    )
    assert run(["--root", root, "data", "add", "--batch", "batch.csv", "--json"]) == 1
    report = payload(capsys.readouterr().out, "{")
    assert len(report["added"]) == 1 and len(report["errors"]) == 1
    assert report["added"][0]["sources"] == ["in.csv"]


def test_data_iter_check_streams_events_and_caps_human_unregistered(tmp_path, capsys):
    root = str(tmp_path)
    init(root, capsys)
    _toy_result(tmp_path, capsys)
    (tmp_path / "results" / "S01.csv").write_text("gain\n0.99\n")
    for i in range(30):
        (tmp_path / "results" / f"U{i:02d}.csv").write_text("x\n1\n")
    from rh import data as data_mod

    events = list(data_mod.DataStore(tmp_path).iter_check())
    kinds = [k for k, _ in events]
    assert kinds[0] == "entries"
    assert kinds.count("problem") == 1 and kinds.count("unregistered") == 30
    capsys.readouterr()
    assert run(["--root", root, "data", "check"]) == 1
    out = capsys.readouterr().out
    assert "more unregistered result(s)" in out
    assert "U29.csv" not in out  # capped human stream; --json has the full list
    assert run(["--root", root, "data", "check", "--json"]) == 1
    report = payload(capsys.readouterr().out, "{")
    assert len(report["unregistered"]) == 30
