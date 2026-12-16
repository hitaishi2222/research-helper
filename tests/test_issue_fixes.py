"""0.3.0 — the 2026-12-10 issue batch, pinned.

Each test names the defect it keeps fixed: a tailored role file that cannot be
migrated, a checklist that disagrees with doctor, a board whose task path cannot
be corrected, a spawn that does not link its task, a re-attest with no record,
a plan with its own step ids, a report that always looks stale, and the local
web UI over the knowledge DB.
"""

import json
from pathlib import Path

import pytest

from rh import agentstate, agents, checklist, cli, data, knowledge, kweb, tasks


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


# -- role files: the clause refresh -------------------------------------------


def test_refresh_clauses_appends_only_new_lines(tmp_path):
    text = agents.default_content("writer")
    stale = "\n".join(
        line
        for line in text.splitlines()
        if "contract: rh" not in line
        and "write your report to `.rh/reports/" not in line
    )
    stale = stale.replace(
        "May not: introduce evidence", "May not: our own limit; introduce evidence"
    )
    new, added = agents.refresh_clauses(stale, "writer")
    assert added == [
        "- write your report to `.rh/reports/<your backend name>.md`: what you changed, the"
    ]
    assert agents.CONTRACT_MARK in new
    assert "May not: our own limit; introduce evidence" in new  # a tailored line stays
    assert "write your report to `.rh/reports/" in new  # the missing clause arrives
    # idempotent: a second pass adds nothing
    assert agents.refresh_clauses(new, "writer")[1] == []


def test_refresh_clauses_replaces_an_old_marker_instead_of_stacking_it(tmp_path):
    text = agents.default_content("researcher").replace(
        agents.CONTRACT_MARK, "contract: rh 0.2.6"
    )
    new, changed = agents.refresh_clauses(text, "researcher")
    assert new.count("contract: rh") == 1
    assert agents.CONTRACT_MARK in new
    assert changed[0].startswith("contract: rh ")


def test_refresh_clauses_keeps_a_project_rewrite(tmp_path):
    text = agents.default_content("orchestrator")
    rewritten = "\n".join(
        "- side work is always a side project, never scope drift"
        if line.startswith("- side work (a talk deck")
        else line
        for line in text.splitlines()
    )
    new, added = agents.refresh_clauses(rewritten, "orchestrator")
    assert "side work is always a side project" in new
    assert added == []


def test_agent_write_refresh_clauses_archives_and_updates_the_contract(
    project, tmp_path, capsys
):
    role = tmp_path / ".rh" / "agents" / "writer.md"
    text = role.read_text()
    role.write_text(
        "\n".join(line for line in text.splitlines() if "contract: rh" not in line)
        + "\n- our own writer rule: keep me\n"
    )
    capsys.readouterr()
    assert (
        run(
            [
                "--root",
                project,
                "agent",
                "write",
                "writer",
                "--refresh-clauses",
                "--json",
            ]
        )
        == 0
    )
    report = payload(capsys.readouterr().out, "{")
    assert "writer" in report["refreshed"]
    updated = role.read_text()
    assert agents.CONTRACT_MARK in updated
    assert "- our own writer rule: keep me" in updated
    assert list((tmp_path / ".rh" / ".bak").rglob("writer.md"))  # archived first


def test_checklist_and_doctor_agree_on_a_stale_contract(project, tmp_path):
    role = tmp_path / ".rh" / "agents" / "orchestrator.md"  # agents.count=1 launches it
    role.write_text(
        role.read_text().replace(agents.CONTRACT_MARK, "contract: rh 0.0.1")
    )
    items = {i["id"]: i for i in checklist.build_checklist(Path(project))["items"]}
    assert items["setup-role-files"]["status"] == "pending"
    assert (
        "predate" in items["setup-role-files"]["detail"]
        or "older contract" in items["setup-role-files"]["detail"]
    )


# -- checklist command + plan ids ---------------------------------------------


def test_checklist_command_rewrites_the_file(project, tmp_path, capsys):
    dest = tmp_path / ".rh" / "CHECKLIST.md"
    dest.unlink()
    capsys.readouterr()
    assert run(["--root", project, "checklist", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert Path(data["file"]) == dest and dest.exists()
    assert data["pending"] >= 0 and "items" in data


def test_plan_with_its_own_step_ids_passes(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / ".rh" / "PLAN.md").write_text(
        "# Plan\n\n### A2 · fit the model\nowner: researcher\nverify: `rh data check`\n\n"
        "### A2R · refit\nowner: researcher\nverify: `pytest -q`\n"
    )
    item = {i["id"]: i for i in checklist.build_checklist(tmp_path)["items"]}[
        "content-plan-verify"
    ]
    assert item["status"] == "ok", item["detail"]


# -- the board: correct a declared value -------------------------------------


def test_tasks_set_corrects_deliverable_and_verify(project, tmp_path, capsys):
    run(
        [
            "--root",
            project,
            "add",
            "task",
            "fold",
            "--id",
            "A2",
            "--deliverable",
            "results/old.csv",
            "--verify",
            "old check",
        ]
    )
    capsys.readouterr()
    assert (
        run(
            [
                "--root",
                project,
                "tasks",
                "set",
                "A2",
                "--deliverable",
                "results/a.csv, results/b.csv",
                "--verify",
                "rh data check",
            ]
        )
        == 0
    )
    task = tasks.TaskStore(tmp_path).get("A2")
    assert task is not None
    assert task["deliverable"] == "results/a.csv, results/b.csv"
    assert task["verify"] == "rh data check"
    # state and fields are two different edits
    assert (
        run(["--root", project, "tasks", "set", "A2", "complete", "--verify", "x"]) == 2
    )


# -- spawn: the task link and the name lock ----------------------------------


def test_spawn_task_points_the_task_at_the_new_report(project, tmp_path, capsys):
    run(
        [
            "--root",
            project,
            "env",
            "set",
            "agents.commands.reviewer=true {prompt_file}",
            "agents.roles.reviewer.model=toy",
        ]
    )
    run(
        [
            "--root",
            project,
            "add",
            "task",
            "report",
            "--id",
            "A2R",
            "--owner",
            "reviewer",
            "--deliverable",
            ".rh/reports/rh-old-REV-1.md",
        ]
    )
    capsys.readouterr()
    assert run(["--root", project, "spawn", "reviewer", "--task", "A2R"]) == 0
    out = capsys.readouterr().out
    assert "rh-" in out and "reviewer" in out
    state = agentstate.open_records(tmp_path)
    assert len(state) == 1
    task = tasks.TaskStore(tmp_path).get("A2R")
    assert task is not None
    assert task["deliverable"] == state[0]["report"]
    assert task["deliverable"].startswith(".rh/reports/rh-")


def test_spawn_refuses_a_task_owned_by_another_role(project, capsys):
    run(["--root", project, "add", "task", "x", "--id", "A1", "--owner", "writer"])
    capsys.readouterr()
    assert (
        run(["--root", project, "spawn", "reviewer", "--task", "A1", "--dry-run"]) == 2
    )


def test_names_in_use_counts_briefs(project, tmp_path):
    briefs = tmp_path / ".rh" / "briefs"
    briefs.mkdir(exist_ok=True)
    (briefs / "rh-demo-RES-1.md").write_text("brief\n")
    env = {"project": {"name": "demo"}}
    assert agentstate.derive_name(tmp_path, env, "researcher") == "rh-demo-RES-2"


# -- data: re-attestation -----------------------------------------------------


def test_data_reattest_records_the_prior_hashes(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "results").mkdir(exist_ok=True)
    (tmp_path / "src" / "s07.py").write_text("print(1)\n")
    (tmp_path / "results" / "S07.csv").write_text("x\n")
    run(["--root", root, "data", "add", "results/S07.csv", "--script", "src/s07.py"])
    capsys.readouterr()
    (tmp_path / "src" / "s07.py").write_text("print(1)\nassert True\n")
    # without --reason the re-attest is refused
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
                "--reattest",
            ]
        )
        == 1
    )
    capsys.readouterr()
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
                "--reattest",
                "--reason",
                "an assert was added; bytes unchanged",
            ]
        )
        == 0
    )
    entry = data.DataStore(tmp_path).load()["entries"][0]
    assert entry["provenance"][-1]["kind"] == "reattest"
    assert entry["provenance"][-1]["reason"].startswith("an assert was added")
    assert entry["provenance"][-1]["script_sha256"]  # the replaced hash is kept
    assert run(["--root", root, "data", "check"]) == 0


# -- preflight: report timestamps and several deliverables --------------------


def test_preflight_accepts_a_report_written_before_completion(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / ".rh" / "reports").mkdir(exist_ok=True)
    (tmp_path / ".rh" / "reports" / "rh-x-REV-1.md").write_text("done\n")
    run(
        [
            "--root",
            root,
            "add",
            "task",
            "report",
            "--id",
            "A2R",
            "--deliverable",
            ".rh/reports/rh-x-REV-1.md",
        ]
    )
    run(["--root", root, "tasks", "set", "A2R", "complete"])
    capsys.readouterr()
    run(["--root", root, "preflight", "--json"])
    findings = payload(capsys.readouterr().out, "{")["findings"]
    assert not [f for f in findings if f["id"].startswith("deliverable-")]


def test_preflight_checks_every_declared_path(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / "results").mkdir(exist_ok=True)
    (tmp_path / "results" / "a.csv").write_text("x\n")
    run(
        [
            "--root",
            root,
            "add",
            "task",
            "two",
            "--id",
            "A2",
            "--deliverable",
            "results/a.csv, results/b.csv",
        ]
    )
    run(["--root", root, "tasks", "set", "A2", "complete"])
    capsys.readouterr()
    assert run(["--root", root, "preflight", "--json"]) == 1
    data = payload(capsys.readouterr().out, "{")
    missing = next(f for f in data["findings"] if f["id"] == "deliverable-missing:A2")
    assert "results/b.csv" in missing["message"]
    (tmp_path / "results" / "b.csv").write_text("y\n")
    capsys.readouterr()
    run(["--root", root, "preflight", "--json"])
    findings = payload(capsys.readouterr().out, "{")["findings"]
    assert not [f for f in findings if f["id"].startswith("deliverable-")]


# -- the knowledge web UI -----------------------------------------------------


@pytest.fixture
def store(tmp_path):
    return knowledge.KnowledgeStore(tmp_path / "knowledge.db")


def test_web_ui_add_edit_delete_and_search(store):
    created = kweb.handle(
        store,
        "POST",
        "/api/entries",
        {
            "kind": "mistake",
            "topic": "Photonics",
            "title": "Swept blind",
            "detail": "counts drifted",
            "fix": "dark frame first",
            "tags": ["optics"],
        },
    )
    assert created[0] == 201 and created[1]["entry"]["topic"] == "photonics"
    ident = created[1]["entry"]["id"]

    listed = kweb.handle(store, "GET", "/api/entries?kind=mistake&topic=photonics", {})
    assert [e["title"] for e in listed[1]["entries"]] == ["Swept blind"]

    edited = kweb.handle(
        store,
        "PUT",
        f"/api/entries/mistake/{ident}",
        {"title": "Swept blind twice", "fix": "dark frame"},
    )
    assert edited[1]["entry"]["title"] == "Swept blind twice"

    found = kweb.handle(store, "GET", "/api/search?q=dark&kind=mistake", {})
    assert [e["id"] for e in found[1]["entries"]] == [ident]

    map_created = kweb.handle(
        store,
        "POST",
        "/api/entries",
        {
            "kind": "map",
            "topic": "photonics",
            "problem": "Frame drops",
            "steps": ["stop the sweep", "re-lock"],
            "variations": [{"when": "still dropping", "then": "replace the cable"}],
        },
    )
    map_entry = map_created[1]["entry"]
    assert map_entry["steps"] == ["stop the sweep", "re-lock"]
    edited_map = kweb.handle(
        store,
        "PUT",
        f"/api/entries/map/{map_entry['id']}",
        {
            "problem": "Frame drops (solved)",
            "steps": ["stop the sweep"],
            "variations": [],
        },
    )[1]["entry"]
    assert edited_map["steps"] == ["stop the sweep"] and edited_map["variations"] == []

    # the reader popup fetches one entry with its links
    shown = kweb.handle(store, "GET", f"/api/entries/mistake/{ident}", {})
    assert shown[0] == 200 and shown[1]["entry"]["detail"] == "counts drifted"
    assert "links" in shown[1]

    # the UI is the user's surface: delete is allowed there
    assert kweb.handle(store, "DELETE", f"/api/entries/mistake/{ident}", {})[0] == 200
    assert store.list_entries("mistake") == []
    assert kweb.handle(store, "GET", "/api/topics", {})[1]["db"].endswith(
        "knowledge.db"
    )


def test_web_ui_rejects_unknown_kinds_and_bad_edits(store):
    assert kweb.handle(store, "PUT", "/api/entries/nonsense/1", {})[0] == 400
    assert kweb.handle(store, "DELETE", "/api/entries/mistake/99", {})[0] == 404
    post = kweb.handle(store, "POST", "/api/entries", {"kind": "mistake", "topic": ""})
    assert post[0] == 400 and "--topic" in post[1]["error"]


def test_web_ui_index_carries_the_run_token():
    assert "%%TOKEN%%" in kweb.INDEX
    assert "X-RH-Token" in kweb.INDEX


def test_learn_serve_is_a_cli_action():
    import inspect

    params = inspect.signature(cli.learn).parameters
    assert {"port", "host", "no_browser"} <= set(params)
    source = inspect.getsource(cli.learn)
    assert '"serve"' in source  # the guard list and the help name it
