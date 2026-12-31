import json
import re
import shutil
from datetime import datetime
from pathlib import Path

import pytest

from rh import (
    agents,
    artifacts,
    checklist,
    cli,
    config,
    notify,
    paths,
    spawn,
    tasks,
    workflow,
)
from rh import agentstate
from rh import __version__


def run(argv):
    return cli.main(argv)


def payload(out, opener):
    return json.loads(out[out.index(opener) :])


def test_init_and_status(tmp_path, capsys):
    root = str(tmp_path)
    assert run(["--root", root, "init"]) == 0
    assert (tmp_path / ".rh").is_dir()
    capsys.readouterr()
    assert run(["--root", root, "status", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["name"] == tmp_path.name
    assert data["initialized"] is True
    assert "agents" not in data  # agent config is not status


def test_env_set_and_show(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    assert run(["--root", root, "env", "set", "literature.search=mytool"]) == 0
    capsys.readouterr()
    assert run(["--root", root, "env", "show", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["literature"]["search"] == "mytool"


def test_config_lives_in_env_json(tmp_path):
    root = tmp_path
    run(["--root", str(root), "init"])
    assert (root / ".rh" / "env.json").exists()
    assert not (root / ".rh" / "ENV.md").exists()
    assert not (root / "ENV.md").exists()


def test_env_set_never_touches_environment_notes(tmp_path):
    root = tmp_path
    run(["--root", str(root), "init"])
    notes = root / ".rh" / "ENVIRONMENT.md"
    notes.write_text("## Environment\n\n- custom tool 1.0\n")
    run(["--root", str(root), "env", "set", "project.git=true"])
    assert notes.read_text() == "## Environment\n\n- custom tool 1.0\n"
    assert json.loads((root / ".rh" / "env.json").read_text())["project"]["git"] is True


def test_pi_template_needs_no_skill_flag():
    """Pi discovers ~/.agents/skills; --skill takes a path, not a bare name."""
    spec = config.load_harnesses()["pi"]
    assert spec["skills_discovered"] is True
    for role, tmpl in spec["commands"].items():
        assert "--skill" not in tmpl, role
    assert any("--skill {skills}" in t for t in spec.get("legacy_commands", []))


def test_agents_skills_key(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    assert run(["--root", root, "env", "set", "agents.skills=research-helper,crw"]) == 0
    capsys.readouterr()
    assert run(["--root", root, "env", "show", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["agents"]["skills"] == ["research-helper", "crw"]


def test_role_files_are_populated_not_blank(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    capsys.readouterr()
    for role in agents.STARTER_ROLES:
        text = agents.read_role(tmp_path, role)
        assert text and "Role: " in text, role
        # no fill-in blanks survive into the generated starter
        assert "<what this agent" not in text, role
        assert "<artifacts and directories" not in text, role
        assert "agents.commands.%s" % role in text, role
        # generalized starter: no project facts baked in, tailoring is the Orchestrator's
        assert "Tailor for this project" in text, role
        for fact in ("papers/", "results/", "src/", "MANUSCRIPT.md", "phase 3"):
            assert fact not in text, (role, fact)


def test_status_contract_carries_the_history_cap():
    """The artifact contract is what `rh info STATUS.md` and the agent read."""
    spec = artifacts.ARTIFACTS["STATUS.md"]
    text = " ".join(
        [spec["purpose"], *spec["sections"], *spec["rules"], spec["template"]]
    )
    assert "waivers:" in text
    assert "last 10" in text or "last ten" in text
    assert ".rh/logs/" in text


def test_orchestrator_role_carries_the_new_status_shape(tmp_path, capsys):
    run(["--root", str(tmp_path), "init", "--non-interactive"])
    text = agents.read_role(tmp_path, "orchestrator") or ""
    assert "`waivers:`" in text
    assert "last ten" in text and ".rh/logs/" in text
    assert "waiver is recorded in STATUS.md by rule number" not in text


def test_orchestrator_scaffold_names_board_edits_and_the_rh_version():
    text = agents.default_content("orchestrator")
    assert "rh tasks rm" in text and "rh tasks reorder" in text
    assert ".rh/tasks.json" in text and "current_phase" in text
    assert "`.rh/ENVIRONMENT.md`" in text and "`rh` version" in text


def test_checklist_survives_a_non_utf8_status(tmp_path):
    """One odd byte must not take the checklist down (the file is still readable)."""
    run(["--root", str(tmp_path), "init", "--non-interactive"])
    (tmp_path / ".rh" / "tasks.json").write_text(
        json.dumps({"version": 1, "project_name": "", "current_phase": 6, "tasks": []})
    )
    paths.artifact_path(tmp_path, "STATUS.md").write_bytes(
        b"phase: 6 IMPLEMENT | step: S02\nhistory:\n- S02 done \xff\xfe\n"
    )
    by_id = {i["id"]: i for i in checklist.build_checklist(tmp_path)["items"]}
    assert by_id["content-status-history"]["status"] == "ok"


def test_init_refreshes_only_untouched_stub_roles(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    capsys.readouterr()
    # a pre-0.1.5 blank stub is replaced; an edited file is left alone
    stub = tmp_path / ".rh" / "agents" / "writer.md"
    stub.write_text("# WRITER agent\n\nRole: <what this agent is for — one sentence>\n")
    edited = tmp_path / ".rh" / "agents" / "reviewer.md"
    edited.write_text("# REVIEWER agent\n\nRole: our own reviewer rules.\n")
    agents.write_all(tmp_path)
    assert "<what this agent" not in stub.read_text()
    assert edited.read_text() == "# REVIEWER agent\n\nRole: our own reviewer rules.\n"
    # the refreshed scaffold carries the completion contract
    refreshed = stub.read_text()
    assert ".rh/reports/<your backend name>.md" in refreshed
    assert "rh agent done <your backend name>" in refreshed


def test_add_task_and_list(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    assert (
        run(
            [
                "--root",
                root,
                "add",
                "task",
                "do it",
                "--id",
                "S01",
                "--subtask",
                "step a",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert run(["--root", root, "tasks", "set", "S01.1", "working"]) == 0
    capsys.readouterr()
    assert run(["--root", root, "tasks", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["tasks"][0]["id"] == "S01"
    assert data["tasks"][0]["subtasks"][0]["state"] == "working"


def test_cancelled_is_a_state_that_resolves_progress(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    for tid in ("S01", "S02"):
        run(["--root", root, "add", "task", "step", "--id", tid])
    capsys.readouterr()
    assert run(["--root", root, "tasks", "set", "S01", "complete"]) == 0
    assert run(["--root", root, "tasks", "set", "S02", "cancelled"]) == 0
    capsys.readouterr()
    assert run(["--root", root, "tasks", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    # cancelled is not idle waste: it counts as resolved, never as complete
    assert data["summary"]["cancelled"] == 1
    assert data["summary"]["idle"] == 0
    assert data["summary"]["complete"] == 1
    assert data["summary"]["pct"] == 100


def test_cancelled_hidden_from_the_board_with_a_footer(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    for tid in ("S01", "S02", "S03"):
        run(["--root", root, "add", "task", f"step {tid}", "--id", tid])
    run(["--root", root, "tasks", "set", "S01", "working"])
    run(["--root", root, "tasks", "set", "S02", "cancelled"])
    run(["--root", root, "tasks", "set", "S03", "cancelled"])
    capsys.readouterr()
    assert run(["--root", root, "tasks"]) == 0
    out = capsys.readouterr().out
    assert "S02" not in out and "S03" not in out  # cancelled rows are not listed
    assert "2 tasks cancelled — check with `rh tasks -c`" in out
    assert "2 tasks cancelled" not in out.replace(
        "2 tasks cancelled — check with `rh tasks -c`", ""
    )


def test_cancelled_footer_survives_an_empty_board(tmp_path, capsys):
    """Cancelled tasks are the only tasks: the pointer to `-c` must still print."""
    root = str(tmp_path)
    run(["--root", root, "init"])
    for tid in ("A1", "A2"):
        run(["--root", root, "add", "task", tid, "--id", tid])
    run(["--root", root, "tasks", "set", "A1", "cancelled"])
    run(["--root", root, "tasks", "set", "A2", "cancelled"])
    capsys.readouterr()
    assert run(["--root", root, "tasks"]) == 0
    out = capsys.readouterr().out
    assert "2 tasks cancelled — check with `rh tasks -c`" in out
    assert "No tasks yet" not in out
    # a filtered-out view is not an empty board either
    assert run(["--root", root, "tasks", "--state", "working"]) == 0
    assert "2 tasks cancelled" in capsys.readouterr().out


def test_global_options_at_group_level(tmp_path, capsys):
    """`rh <group> --root X <sub>` parses like `rh --root X <group> <sub>`."""
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    capsys.readouterr()
    assert run(["env", "--root", root, "show", "--json"]) == 0
    assert run(["agent", "--root", root, "status", "--json"]) == 0
    assert run(["log", "--root", root, "tail", "--json"]) == 0
    assert run(["skill", "--root", root, "install", "--dest", str(tmp_path / "s")]) == 0


def test_tasks_subcommands_honour_group_level_root(tmp_path, capsys, monkeypatch):
    """`rh tasks --root OTHER phase` must act on OTHER, never on the cwd project.

    This is the mutating group, so a swallowed --root writes to the wrong project.
    """
    here, other = tmp_path / "here", tmp_path / "other"
    for d in (here, other):
        d.mkdir()
        run(["--root", str(d), "init", "--non-interactive"])
    run(["--root", str(other), "tasks", "phase", "4"])  # OTHER is at phase 4
    run(["--root", str(other), "add", "task", "only in other", "--id", "B1"])
    monkeypatch.chdir(here)  # cwd project is at phase 0 and has no B1
    capsys.readouterr()
    # read
    assert run(["tasks", "--root", str(other), "phase", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["phase"] == 4
    # write through the subcommand
    assert run(["tasks", "--root", str(other), "set", "B1", "working"]) == 0
    bitem = tasks.TaskStore(other).get("B1")
    assert bitem is not None and bitem["state"] == "working"
    # and the phase setter must not touch the cwd project
    assert run(["tasks", "--root", str(other), "phase", "3"]) == 0
    assert tasks.TaskStore(other).current_phase() == 3
    assert tasks.TaskStore(here).current_phase() == 0


def test_json_is_one_document_per_command(tmp_path, capsys):
    """Every --json invocation prints exactly one JSON document."""
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    capsys.readouterr()
    for argv in (
        ["add", "task", "T one", "--id", "T1"],
        ["env", "list"],
        ["env", "set", "agents.count=2"],
    ):
        assert run(["--root", root, *argv, "--json"]) == 0
        out = capsys.readouterr().out
        assert out.strip().startswith(("{", "[")) and out.strip().endswith(("}", "]"))
        json.loads(out)  # one parseable document, no concatenation


def test_cancelled_view_and_json(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    for tid in ("S01", "S02"):
        run(["--root", root, "add", "task", f"step {tid}", "--id", tid])
    run(["--root", root, "tasks", "set", "S02", "cancelled"])
    capsys.readouterr()
    assert run(["--root", root, "tasks", "--cancelled"]) == 0
    out = capsys.readouterr().out
    assert "S02" in out and "S01" not in out
    assert run(["--root", root, "tasks", "-c", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert [t["id"] for t in data["tasks"]] == ["S02"]
    assert data["summary"]["total"] == 2  # the summary still describes the board


def test_no_cancelled_footer_when_none_cancelled(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    run(["--root", root, "add", "task", "only step", "--id", "S01"])
    capsys.readouterr()
    assert run(["--root", root, "tasks"]) == 0
    assert "cancelled" not in capsys.readouterr().out


def test_papers_stay_at_root(tmp_path):
    root = tmp_path
    run(["--root", str(root), "init"])
    assert (root / "papers").is_dir()
    assert not (root / ".rh" / "papers").exists()


def test_workflow_builtin_text_view(tmp_path, capsys, monkeypatch):
    src = (
        "flowchart TD\n"
        '    S01["S01 probe"]:::done\n'
        '    S02["S02 build"]:::working\n'
        "    S01 --> S02\n"
    )
    art = workflow.render_text_graph(src)
    assert "S01" in art and "S02" in art
    assert "S01 → S02" in art
    # render_ascii must never end empty when the source has nodes, even with no
    # external ascii renderer installed
    root = tmp_path
    run(["--root", str(root), "init"])
    monkeypatch.setattr(workflow, "ascii_tools", lambda: [])
    art, tool = workflow.render_ascii(root, src)
    assert art and tool == "built-in"


def test_workflow_prefers_drawio_and_exports_png(tmp_path, capsys, monkeypatch):
    root = str(tmp_path)
    run(["--root", str(tmp_path), "init"])
    (tmp_path / ".rh" / "workflow.drawio").write_text("<mxfile/>\n")
    (tmp_path / ".rh" / "workflow.mmd").write_text("flowchart TD\n    S01[probe]\n")

    def fake_export(root_path, src, *, fmt="png", out_name="workflow"):
        out = Path(root_path) / ".rh" / f"{out_name}.{fmt}"
        out.write_bytes(b"png")
        return out, "exported with drawio"

    monkeypatch.setattr(workflow, "drawio_bin", lambda: "/usr/bin/drawio")
    monkeypatch.setattr(workflow, "export_drawio", fake_export)
    capsys.readouterr()
    assert run(["--root", root, "workflow", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["has_workflow"] is True
    assert data["source"] == "drawio"
    assert data["workflow_file"].endswith(".rh/workflow.drawio")
    assert data["rendered"].endswith(".rh/workflow.png")
    assert data["render_message"] == "exported with drawio"
    # the stale check sees the png is newer than the source
    assert run(["--root", root, "workflow"]) == 0
    out = capsys.readouterr().out
    assert "workflow.drawio" in out and ".rh/workflow.png" in out
    assert "Also .rh/workflow.mmd" in out  # the mermaid view survives the migration


def test_workflow_drawio_without_the_cli_is_honest(tmp_path, capsys, monkeypatch):
    root = str(tmp_path)
    run(["--root", str(tmp_path), "init"])
    (tmp_path / ".rh" / "workflow.drawio").write_text("<mxfile/>\n")
    monkeypatch.setattr(workflow, "drawio_bin", lambda: None)
    capsys.readouterr()
    assert run(["--root", root, "workflow", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["rendered"] is None
    assert "not installed" in data["render_message"]
    assert data["source"] == "drawio"


def test_workflow_source_is_drawio_then_mermaid(tmp_path):
    run(["--root", str(tmp_path), "init"])
    assert workflow.source(tmp_path) == (None, "")
    (tmp_path / ".rh" / "workflow.mmd").write_text("flowchart TD\n")
    assert workflow.source(tmp_path)[1] == "mermaid"
    (tmp_path / ".rh" / "workflow.drawio").write_text("<mxfile/>\n")
    assert workflow.source(tmp_path)[1] == "drawio"


def test_status_shows_one_progress_bar(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    run(
        [
            "--root",
            root,
            "add",
            "task",
            "build it",
            "--id",
            "S01",
            "--owner",
            "researcher",
        ]
    )
    run(["--root", root, "add", "task", "read it", "--id", "S02"])
    capsys.readouterr()
    assert run(["--root", root, "status"]) == 0
    out = capsys.readouterr().out
    # the openspec-style duplicate ("Progress: …" + task lanes) is gone
    assert "Progress:" not in out
    assert "Changes (task lanes)" not in out
    # exactly one overall completion line ("N/M tasks · W working · I idle")
    assert out.count("working ·") == 1
    assert "0/2 tasks" in out


def test_resume_uses_env_command_model_thinking_and_skills(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    assert (
        run(
            [
                "--root",
                root,
                "env",
                "set",
                'agents.roles.orchestrator={"provider":"pi","model":"glm-5","thinking":"high"}',
                "agents.skills=research-helper,crw",
                (
                    "agents.commands.orchestrator=pi --model {model} --thinking {thinking} "
                    "--skill {skills} --system-prompt-file {agent_file} --prompt-file {prompt_file}"
                ),
            ]
        )
        == 0
    )
    # also write the role file so {agent_file} resolves to a real path
    run(["--root", root, "agent", "write", "orchestrator"])
    capsys.readouterr()
    assert run(["--root", root, "resume", "--dry-run", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["model"] == "glm-5" and data["thinking"] == "high"
    assert data["source"] == "agents.commands.orchestrator"
    assert data["argv"][:5] == ["pi", "--model", "glm-5", "--thinking", "high"]
    assert data["argv"][5:7] == ["--skill", "research-helper,crw"]
    agent_arg = data["argv"].index("--system-prompt-file") + 1
    assert data["argv"][agent_arg].endswith(".rh/agents/orchestrator.md")
    # the template takes the prompt file, so the prompt must not be appended twice
    assert data["argv"][-1].endswith("resume-prompt.md")
    assert data["skills"] == ["research-helper", "crw"]
    assert data["notes"] == []
    # the first message is the skill read, nothing else
    assert "Load the `research-helper` skill" in data["prompt"]
    assert "pi/glm-5" not in data["prompt"]
    # {agent_file} is wired through the template, so the role file is not duplicated
    assert "ORCHESTRATOR agent" not in data["prompt"]


def test_resume_notes_when_env_does_not_pass_the_model(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            'agents.roles.orchestrator={"provider":"pi","model":"glm-5"}',
            "agents.commands.orchestrator=pi --system-prompt-file {agent_file} --prompt-file {prompt_file}",
        ]
    )
    capsys.readouterr()
    assert run(["--root", root, "resume", "--dry-run", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["argv"][0] == "pi" and "--prompt-file" in data["argv"]
    assert any("model glm-5 is NOT passed" in n for n in data["notes"])


def test_skill_note_is_suppressed_for_the_orchestrator():
    """The orchestrator must see every skill, so a missing {skills} is not a warning."""
    env = config.deep_merge(
        config.DEFAULT_ENV,
        {
            "agents": {
                "commands": {"default": "acme --model {model} {prompt}"},
                "skills": ["research-helper"],
            }
        },
    )
    root = Path("/tmp/x")
    worker = spawn.launch_plan(root, env, "researcher", "hi", root / "p.md")
    chair = spawn.launch_plan(root, env, "orchestrator", "hi", root / "p.md")
    assert any("not restricted at the CLI" in n for n in worker["notes"])
    assert not any("not restricted at the CLI" in n for n in chair["notes"])


def test_pi_skill_discovery_suppresses_the_skill_flag_note():
    """Pi discovers ~/.agents/skills itself, so the shipped default needs no --skill."""
    env = config.deep_merge(
        config.DEFAULT_ENV,
        {
            "agents": {
                "commands": {"default": "pi --model {model} {prompt}"},
                "skills": ["research-helper"],
            }
        },
    )
    root = Path("/tmp/x")
    plan = spawn.launch_plan(root, env, "researcher", "hi", root / "p.md")
    assert not any("not restricted at the CLI" in n for n in plan["notes"])
    assert "--skill" not in " ".join(plan["argv"])


def test_spawn_uses_role_command_and_role_tasks(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    run(
        [
            "--root",
            root,
            "add",
            "task",
            "kernel",
            "--id",
            "S01",
            "--owner",
            "researcher",
            "--deliverable",
            "results/S01.csv",
            "--verify",
            "pytest -q",
        ]
    )
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.roles.researcher.model=gpt-5",
            "agents.commands.researcher=pi --model {model} {prompt}",
        ]
    )
    capsys.readouterr()
    assert (
        run(["--root", root, "spawn", "researcher", "do S01", "--dry-run", "--json"])
        == 0
    )
    data = payload(capsys.readouterr().out, "{")
    assert data["role"] == "researcher"
    assert data["argv"][0] == "pi" and "gpt-5" in data["argv"]
    assert data["source"] == "agents.commands.researcher"
    assert data["model"] == "gpt-5"
    assert "owner=researcher" in data["prompt"]
    assert "[idle] S01 kernel" in data["prompt"]
    assert "deliverable: results/S01.csv" in data["prompt"]
    assert "do S01" in data["prompt"]
    assert "rh info" in data["prompt"]
    assert data["mode"] in ("pane", "background")
    # the launch message is one line naming the brief; the instructions live inside it
    assert data["launch"] == f"Read {data['brief']} and execute it."
    assert "do S01" not in data["launch"]
    assert data["brief"] == f".rh/briefs/{data['agent_name']}.md"
    assert data["report"] == f".rh/reports/{data['agent_name']}.md"
    assert data["report"] in data["prompt"]
    # --dry-run writes nothing, not even the brief
    assert data["prompt_file"].endswith(f".rh/briefs/{data['agent_name']}.md")
    assert not Path(data["prompt_file"]).exists()
    assert data["spawned"] is False


def test_spawn_writes_the_brief_and_the_one_line_launch(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.commands.researcher=pi --model {model} {prompt}",
            "agents.spawn=true {command}",
        ]
    )
    capsys.readouterr()
    instruction = "first paragraph\nsecond paragraph, much longer than a pane line"
    assert run(["--root", root, "spawn", "researcher", instruction]) == 0
    brief = next((tmp_path / ".rh" / "briefs").glob("*.md"))
    text = brief.read_text()
    assert "first paragraph" in text and "second paragraph" in text
    assert ".rh/reports/" in text and "rh agent done" in text
    # the pane got one line, not the brief
    out = capsys.readouterr().out
    assert instruction not in out
    assert f"Read .rh/briefs/{brief.stem}.md and execute it." in out
    state = json.loads(next((tmp_path / ".rh" / "agents").glob("*.json")).read_text())
    assert state["state"] == "open" and state["name"] == brief.stem
    assert state["brief"] == f".rh/briefs/{brief.stem}.md"


def test_agent_names_are_mechanically_unique(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "project.name=Fiber Noise",
            "agents.commands.researcher=pi --model {model} {prompt}",
            "agents.spawn=true {command}",
        ]
    )
    capsys.readouterr()
    names = []
    for _ in range(2):
        assert run(["--root", root, "spawn", "researcher", "go", "--force"]) == 0
    names = sorted(p.stem for p in (tmp_path / ".rh" / "agents").glob("*.json"))
    assert names == ["rh-fiber-noise-RES-1", "rh-fiber-noise-RES-2"]
    # briefs never overwrite each other
    assert len(list((tmp_path / ".rh" / "briefs").glob("*.md"))) == 2
    assert (
        run(["--root", root, "spawn", "researcher", "go", "--force", "--name", "pilot"])
        == 0
    )
    assert (tmp_path / ".rh" / "agents" / "rh-fiber-noise-RES-pilot.json").exists()


def test_agent_names_continue_from_legacy_names(tmp_path):
    """A project that already ran fourteen researchers starts at RES-15."""
    from rh import agentstate

    (tmp_path / ".rh" / "agents").mkdir(parents=True)
    for n in [""] + [str(i) for i in range(2, 15)]:
        name = "rh-optics-researcher" + (f"-{n}" if n else "")
        (tmp_path / ".rh" / "agents" / f"{name}.json").write_text("{}")
    env = {"project": {"name": "Optics"}, "agents": {}}
    assert agentstate.derive_name(tmp_path, env, "researcher") == "rh-optics-RES-15"
    assert agentstate.derive_name(tmp_path, env, "reviewer") == "rh-optics-REV-1"
    assert agentstate.role_tag("coder") == "COD"


def test_agent_names_continue_from_short_0_2_6_names(tmp_path):
    """The short RES-3 files 0.2.6 wrote still advance the number, now prefixed."""
    from rh import agentstate

    (tmp_path / ".rh" / "agents").mkdir(parents=True)
    for n in (1, 2, 3):
        (tmp_path / ".rh" / "agents" / f"RES-{n}.json").write_text("{}")
    env = {"project": {"name": "Optics"}, "agents": {}}
    assert agentstate.derive_name(tmp_path, env, "researcher") == "rh-optics-RES-4"
    # the project prefix is what keeps two projects out of one pane namespace
    env2 = {"project": {"name": "Fiber Noise"}, "agents": {}}
    assert (
        agentstate.derive_name(tmp_path, env2, "researcher") == "rh-fiber-noise-RES-4"
    )


def test_spawn_unknown_role_and_missing_command(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    capsys.readouterr()
    assert run(["--root", root, "spawn", "coder", "hi"]) == 2
    assert "unknown role" in capsys.readouterr().err
    # a known role with no command template anywhere is a clear error, not a crash
    assert run(["--root", root, "spawn", "reviewer", "hi"]) == 1
    assert "no launch command" in capsys.readouterr().err


def test_custom_role_command_is_settable(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    assert (
        run(["--root", root, "env", "set", "agents.commands.coder=pi --model {model}"])
        == 0
    )
    capsys.readouterr()
    assert (
        run(["--root", root, "spawn", "coder", "write it", "--dry-run", "--json"]) == 0
    )
    data = payload(capsys.readouterr().out, "{")
    assert data["argv"][0] == "pi"
    assert data["source"] == "agents.commands.coder"


def test_info_lists_and_describes_artifacts(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    capsys.readouterr()
    assert run(["--root", root, "info", "--json"]) == 0
    listed = payload(capsys.readouterr().out, "[")
    assert [a["file"] for a in listed][:2] == ["ENVIRONMENT.md", "PROBLEM.md"]
    assert {a["file"] for a in listed} >= {"PLAN.md", "STATUS.md", "DELIVERABLE"}

    assert run(["--root", root, "info", "plan"]) == 0
    out = capsys.readouterr().out
    assert "PLAN.md" in out and "verify:" in out and "owner:" in out

    assert run(["--root", root, "info", ".rh/STATUS.md", "--template"]) == 0
    assert "phase:" in capsys.readouterr().out

    assert run(["--root", root, "info", "nope"]) == 1
    assert "unknown artifact" in capsys.readouterr().err


def test_launch_plan_template_engine():
    env = config.deep_merge(
        config.DEFAULT_ENV,
        {
            "agents": {
                "commands": {
                    "default": "pi --model {model} --thinking {thinking} {prompt}"
                },
                "skills": ["research-helper"],
            }
        },
    )
    root = Path("/tmp/x")
    plan = spawn.launch_plan(root, env, "writer", "hi", root / "p.md")
    # an unset model/thinking drops the flag instead of passing an empty value
    assert plan["argv"] == ["pi", "hi"]
    assert any("model is empty" in n for n in plan["notes"])

    env["agents"]["roles"]["writer"] = {
        "provider": "pi",
        "model": "glm-4",
        "thinking": "low",
    }
    plan = spawn.launch_plan(root, env, "writer", "hi", root / "p.md")
    assert plan["argv"] == ["pi", "--model", "glm-4", "--thinking", "low", "hi"]
    # shell variables in a template survive (only {placeholders} are substituted)
    assert (
        spawn.substitute("cd ${HOME} && pi {prompt}", {"prompt": "x"})
        == "cd ${HOME} && pi x"
    )


def test_skill_install(tmp_path):
    dest = tmp_path / "skills" / "research-helper"
    assert run(["skill", "install", "--dest", str(dest)]) == 0
    skill = dest / "SKILL.md"
    assert skill.exists()
    assert "research-helper" in skill.read_text(encoding="utf-8")[:2000]


def test_spawn_terminal_detects_shell_and_split(tmp_path, capsys, monkeypatch):
    root = str(tmp_path)
    run(["--root", root, "init"])
    monkeypatch.setenv("SHELL", "/usr/bin/fish")
    run(["--root", root, "env", "set", "agents.split=vertical"])
    capsys.readouterr()
    assert (
        run(["--root", root, "spawn", "terminal", "echo hi", "--dry-run", "--json"])
        == 0
    )
    data = payload(capsys.readouterr().out, "{")
    assert data["terminal"] is True
    assert data["shell"] == "fish"
    assert data["split"] == "vertical"
    assert data["argv"][:2] == ["fish", "-c"]
    assert data["argv"][2].startswith("echo hi\n")
    assert "exec fish" in data["argv"][2]
    assert data["mode"] in ("pane", "background")
    assert data["spawned"] is False


def test_spawn_terminal_and_missing_split_note(tmp_path, capsys, monkeypatch):
    root = str(tmp_path)
    run(["--root", root, "init"])
    monkeypatch.setenv("SHELL", "/bin/zsh")
    capsys.readouterr()
    assert run(["--root", root, "spawn", "terminal", "ls", "--dry-run", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["shell"] == "zsh"
    assert any("agents.split is not set" in n for n in data["notes"])


def test_agents_write_list_and_spawn_uses_role_file(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.commands.researcher=pi --model {model} {prompt}",
        ]
    )
    capsys.readouterr()
    assert run(["--root", root, "agent", "write"]) == 0
    capsys.readouterr()
    assert (tmp_path / ".rh" / "agents" / "researcher.md").exists()
    assert run(["--root", root, "agent", "info", "researcher"]) == 0
    assert "RESEARCHER agent" in capsys.readouterr().out
    capsys.readouterr()
    assert (
        run(["--root", root, "spawn", "researcher", "do S01", "--dry-run", "--json"])
        == 0
    )
    data = payload(capsys.readouterr().out, "{")
    assert "Role file (.rh/agents/<role>.md)" in data["prompt"]
    assert "Owns:" in data["prompt"] and "# RESEARCHER agent" in data["prompt"]
    assert "agents.commands.researcher" in data["prompt"]


def test_agent_list_includes_configured_roles(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.commands.coder=pi --model {model} {prompt}",
        ]
    )
    capsys.readouterr()
    assert run(["--root", root, "agent", "list"]) == 0
    out = capsys.readouterr().out
    assert "coder" in out and "rh agent write coder" in out
    assert run(["--root", root, "agent", "list", "--json"]) == 0
    data = payload(capsys.readouterr().out, "[")
    assert any(r["role"] == "coder" and r["exists"] is False for r in data)


def test_agent_info_renders_markdown_and_json_keeps_raw(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    capsys.readouterr()
    assert run(["--root", root, "agent", "info", "researcher"]) == 0
    out = capsys.readouterr().out
    assert "RESEARCHER agent" in out
    assert "# RESEARCHER agent" not in out  # heading marker is styled, not printed
    assert run(["--root", root, "agent", "info", "researcher", "--json"]) == 0
    content = payload(capsys.readouterr().out, "{")["content"]
    assert content.startswith("# RESEARCHER agent")


def test_agent_write_preserves_an_edited_file(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    edited = tmp_path / ".rh" / "agents" / "reviewer.md"
    edited.write_text("# REVIEWER agent\n\nRole: ours.\n")
    capsys.readouterr()
    assert run(["--root", root, "agent", "write", "reviewer"]) == 0
    assert edited.read_text() == "# REVIEWER agent\n\nRole: ours.\n"


def test_plural_agents_command_is_removed(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    capsys.readouterr()
    assert run(["--root", root, "agents", "researcher"]) == 2
    assert run(["--root", root, "agent"]) == 2


def test_checklist_reports_live_items(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    capsys.readouterr()
    data = checklist.build_checklist(tmp_path)
    ids = {i["id"] for i in data["items"]}
    assert {
        "setup-config",
        "phase-0",
        "rule-9",
        "rule-10",
        "rule-11",
        "rule-12",
        "rule-13",
        "rule-14",
        "plan-approved",
        "critique-veto",
    } <= ids
    assert data["phase_name"] == "0 CONFIG"
    assert data["pending"] >= 1
    assert "STATUS.md" in (tmp_path / ".rh" / "CHECKLIST.md").read_text()


def test_doctor_reports_shell_and_templates(tmp_path, capsys):
    # `sh` exists on every CI runner; fish/pi do not
    root = str(tmp_path)
    run(["--root", root, "init"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.shell=sh",
            "agents.split=vertical",
            "agents.commands.researcher=sh --model {model} --system-prompt-file {agent_file} --prompt-file {prompt_file}",
        ]
    )
    run(["--root", root, "agent", "write", "researcher"])
    capsys.readouterr()
    assert run(["--root", root, "doctor", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    ids = {c["id"]: c for c in data["checks"]}
    assert ids["shell"]["ok"] is True
    assert ids["split"]["ok"] is True
    assert ids["commands.researcher.placeholders"]["ok"] is True
    assert ids["role-file.researcher"]["ok"] is True


def test_doctor_warns_about_a_bare_pi_skill_name(tmp_path, capsys, monkeypatch):
    """Pi reads --skill as a path; a bare skill name is the 0.2.6 mistake."""
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.cli=pi",
            "agents.commands.researcher=pi --model {model} --skill {skills} "
            "--append-system-prompt {agent_file} {prompt}",
        ]
    )
    capsys.readouterr()
    assert run(["--root", root, "doctor", "--json"]) == 0
    ids = {c["id"]: c for c in payload(capsys.readouterr().out, "{")["checks"]}
    warn = ids["commands.researcher.skill-path"]
    assert warn["ok"] is True and warn["warn"] is True
    assert "rh init --force" in warn["detail"]


def test_doctor_warns_when_a_role_lacks_the_completion_clause(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.shell=sh",
            "agents.split=vertical",
            "agents.commands.researcher=sh --model {model} --system-prompt-file {agent_file} --prompt-file {prompt_file}",
        ]
    )
    role = tmp_path / ".rh" / "agents" / "researcher.md"
    role.write_text("# RESEARCHER agent\n\nRole: ours.\n")
    capsys.readouterr()
    # advisory only: reports it, still exits 0
    assert run(["--root", root, "doctor", "--json"]) == 0
    ids = {c["id"]: c for c in payload(capsys.readouterr().out, "{")["checks"]}
    assert (
        ids["role-completion"]["warn"] is True and ids["role-completion"]["ok"] is True
    )
    assert "researcher" in ids["role-completion"]["detail"]
    assert run(["--root", root, "doctor"]) == 0
    assert "[⚠]" in capsys.readouterr().out
    # adding the clause quiets it
    role.write_text(role.read_text() + "\nfinding: rh agent done <your backend name>\n")
    capsys.readouterr()
    assert run(["--root", root, "doctor", "--json"]) == 0
    ids = {c["id"]: c for c in payload(capsys.readouterr().out, "{")["checks"]}
    assert ids["role-completion"]["warn"] is False


def test_doctor_fails_when_no_command_template(tmp_path, capsys):
    """A fresh project has no launch command — doctor must say so, not pass."""
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    capsys.readouterr()
    assert run(["--root", root, "doctor", "--json"]) == 1
    data = payload(capsys.readouterr().out, "{")
    assert {c["id"]: c for c in data["checks"]}["commands"]["ok"] is False


def test_env_set_warns_when_agent_file_missing(tmp_path, capsys):
    """A command template without {agent_file}/{prompt} is reported at `env set` time."""
    root = str(tmp_path)
    run(["--root", root, "init"])
    capsys.readouterr()
    assert (
        run(
            [
                "--root",
                root,
                "env",
                "set",
                "agents.commands.researcher=pi --model {model} {prompt}",
            ]
        )
        == 0
    )
    assert "missing {agent_file}" in capsys.readouterr().out


def test_skills_list_expansion(tmp_path):
    from rh import config, spawn

    env = config.deep_merge(
        config.DEFAULT_ENV,
        {
            "agents": {
                "commands": {
                    "default": "pi --skill {skills:list} --prompt-file {prompt_file}"
                },
                "skills": ["a", "b"],
            }
        },
    )
    plan = spawn.launch_plan(tmp_path, env, "writer", "hi", tmp_path / "p.md")
    assert plan["argv"] == [
        "pi",
        "--skill",
        "a",
        "b",
        "--prompt-file",
        str(tmp_path / "p.md"),
    ]


def test_agent_file_contents_placeholder(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    run(["--root", root, "agent", "write", "researcher"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.commands.researcher=pi --system {agent_file_contents} --prompt-file {prompt_file}",
        ]
    )
    capsys.readouterr()
    assert (
        run(["--root", root, "spawn", "researcher", "do S01", "--dry-run", "--json"])
        == 0
    )
    data = payload(capsys.readouterr().out, "{")
    assert "# RESEARCHER agent" in " ".join(data["argv"])


def test_checklist_v2_content_items(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    capsys.readouterr()
    data = checklist.build_checklist(tmp_path)
    ids = {i["id"] for i in data["items"]}
    assert {
        "content-status-header",
        "content-plan-verify",
        "content-lit-doi",
        "content-one-layout",
    } <= ids


def test_gate_problems_are_visible_in_tasks(tmp_path, capsys):
    """`rh gate check` is gone: the same content rides on the task board."""
    root = str(tmp_path)
    run(["--root", root, "init"])
    capsys.readouterr()
    assert run(["--root", root, "tasks", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert "phase" in data["gate"] and "ok" in data["gate"]
    assert run(["--root", root, "gate", "check"]) == 2


def test_log_tail_and_handoff(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    capsys.readouterr()
    assert run(["--root", root, "log", "tail", "--json"]) == 0
    assert run(["--root", root, "handoff", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["pending"] is False and data["text"] == ""
    assert (tmp_path / ".rh" / "HANDOFF.md").exists()


def _status_header(phase: int, step: str = "S07", waivers: str = "") -> str:
    return (
        f"# Status — t\nphase: {phase} IMPLEMENT | step: {step} | updated: 2026-01-01T00:00:00Z\n"
        f"blockers: none\nwaivers:\n{waivers or '- none'}\nhistory:\n- 2026-01-01 S07 done\n"
    )


def _all_artifacts(root: Path, phase: int):
    """Satisfy the artifact gates up to phase 5 so preflight has an arbiter."""
    rh = root / ".rh"
    (rh / "PROBLEM.md").write_text("# Problem\n\n## Purpose\nx\n")
    (rh / "ENVIRONMENT.md").write_text("## Environment\n- python 3.13\n")
    (rh / "LITERATURE.md").write_text("## Papers\n- x\n")
    (rh / "PLAN.md").write_text("# Plan\n\n### S01 thing\nverify: `pytest -q`\n")
    (rh / "STATUS.md").write_text(_status_header(phase))
    store = tasks.TaskStore(root)
    store.set_phase(phase)


def test_status_header_parser_tolerates_emphasis():
    from rh import statusmd

    assert statusmd.parse_header(_status_header(6))["phase"] == 6
    assert (
        statusmd.parse_header(
            "phase: **4 PLAN** | step: **S02** | updated: **2026-01-01**"
        )["phase"]
        == 4
    )
    missing = statusmd.parse_header("# Status\nnothing here\n")
    assert missing == {"phase": None, "step": None, "updated": None}
    assert statusmd.waivers(
        _status_header(5, waivers="- rule 9: stale by agreement\n")
    ) == {9}
    # a rule number in history is a sentence, not a waiver
    assert (
        statusmd.waivers("waivers:\n- none\nhistory:\n- rule 11 mentioned\n") == set()
    )


def test_preflight_names_the_source_that_lies(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    _all_artifacts(tmp_path, 5)
    # board 5, artifacts 5, STATUS.md says 4 -> STATUS.md is the liar
    (tmp_path / ".rh" / "STATUS.md").write_text(_status_header(4))
    capsys.readouterr()
    assert run(["--root", root, "preflight", "--json"]) == 1
    data = payload(capsys.readouterr().out, "{")
    assert data["sources"]["board"]["phase"] == 5
    assert data["sources"]["artifacts"]["phase"] == 5
    assert data["fix_first"] == "STATUS.md"
    finding = next(f for f in data["findings"] if f["id"] == "phase-disagreement")
    assert finding["severity"] == "error" and finding["source"] == "STATUS.md"
    assert "artifacts >" in data["precedence"]
    # fix the file: no error, exit 0
    (tmp_path / ".rh" / "STATUS.md").write_text(_status_header(5))
    capsys.readouterr()
    assert run(["--root", root, "preflight", "--json"]) == 0
    assert payload(capsys.readouterr().out, "{")["ok"] is True


def test_preflight_missing_deliverable_fails_and_writes_nothing(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    _all_artifacts(tmp_path, 5)
    run(
        [
            "--root",
            root,
            "add",
            "task",
            "kernel",
            "--id",
            "S01",
            "--phase",
            "5",
            "--deliverable",
            "results/S01.csv",
        ]
    )
    run(["--root", root, "tasks", "set", "S01", "complete"])
    before = {
        p: p.stat().st_mtime_ns for p in (tmp_path / ".rh").rglob("*") if p.is_file()
    }
    capsys.readouterr()
    assert run(["--root", root, "preflight", "--json"]) == 1
    data = payload(capsys.readouterr().out, "{")
    missing = next(f for f in data["findings"] if f["id"] == "deliverable-missing:S01")
    assert missing["rule"] == 7 and missing["source"] == "artifacts"
    after = {
        p: p.stat().st_mtime_ns for p in (tmp_path / ".rh").rglob("*") if p.is_file()
    }
    assert before == after  # preflight never writes
    (tmp_path / "results").mkdir(exist_ok=True)
    (tmp_path / "results" / "S01.csv").write_text("x\n")
    capsys.readouterr()
    assert run(["--root", root, "preflight"]) == 0


def test_preflight_working_without_an_agent_is_advisory(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    _all_artifacts(tmp_path, 5)
    run(["--root", root, "add", "task", "kernel", "--id", "S01", "--phase", "5"])
    run(["--root", root, "tasks", "set", "S01", "working"])
    capsys.readouterr()
    # agents.count=1: the Orchestrator wears the hat; no separate pane is owed
    assert run(["--root", root, "preflight", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert not [f for f in data["findings"] if f["id"] == "working-without-agent:S01"]
    # with a parallel agent configured, a working task with no open agent warns
    run(["--root", root, "env", "set", "agents.count=2"])
    capsys.readouterr()
    assert run(["--root", root, "preflight", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    advisory = next(
        f for f in data["findings"] if f["id"] == "working-without-agent:S01"
    )
    assert advisory["severity"] == "advisory" and advisory["rule"] == 13
    # a rule-11 waiver shows up as waived, and does not fail the run
    (tmp_path / ".rh" / "STATUS.md").write_text(
        _status_header(5, waivers="- rule 13: pane closed by the user\n")
    )
    capsys.readouterr()
    assert run(["--root", root, "preflight", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    finding = next(
        f for f in data["findings"] if f["id"] == "working-without-agent:S01"
    )
    assert finding["waived"] is True and data["ok"] is True


def test_preflight_is_listed_and_reports_a_clean_project(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    _all_artifacts(tmp_path, 5)
    capsys.readouterr()
    assert run(["--root", root, "--help"]) == 0
    assert "preflight" in capsys.readouterr().out
    assert run(["--root", root, "preflight"]) == 0
    out = capsys.readouterr().out
    assert "precedence: artifacts > STATUS.md > board and logs" in out


def _manuscript(root: Path, body: str):
    (root / ".rh").mkdir(parents=True, exist_ok=True)
    (root / ".rh" / "MANUSCRIPT.md").write_text(body)


def _register_result(root: Path, result: str = "results/S01.csv") -> None:
    """Register a fixture result so `rh verify` sees provenance, not just a file."""
    (root / "src").mkdir(exist_ok=True)
    (root / "src" / "make_fixture.py").write_text("print('fixture')\n")
    assert (
        run(
            [
                "--root",
                str(root),
                "data",
                "add",
                result,
                "--script",
                "src/make_fixture.py",
            ]
        )
        == 0
    )


def test_verify_pairs_claims_with_their_cited_files(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / "results" / "S01.csv").write_text("power,gain\n12,0.420\n")
    _register_result(tmp_path)
    _manuscript(
        tmp_path,
        """# Title

## Results

The gain was 0.42 at 12 mW.
evidence: results/S01.csv

As Smith reports [2020], the trend holds.
evidence: results/S01.csv
""",
    )
    capsys.readouterr()
    # 1.20-style formatting differences are the same value (0.420 in the CSV)
    assert run(["--root", root, "verify", "--strict", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["ok"] is True and data["claims"] == 2


def test_verify_flags_an_unmatched_number_and_a_missing_file(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / "results" / "S01.csv").write_text("gain\n0.42\n")
    _register_result(tmp_path)
    # 0.99 lives only in an uncited file: the cite is what the check reads
    (tmp_path / "results" / "other.csv").write_text("gain\n0.99\n")
    _manuscript(
        tmp_path,
        """## Results

The gain was 0.99 and 0.42.
evidence: results/S01.csv

A second claim.
evidence: results/MISSING.csv
""",
    )
    before = (tmp_path / ".rh" / "MANUSCRIPT.md").read_text()
    capsys.readouterr()
    assert run(["--root", root, "verify", "--json"]) == 1
    data = payload(capsys.readouterr().out, "{")
    types = [f["type"] for f in data["findings"]]
    assert "unmatched-number" in types and "missing-file" in types
    unmatched = next(f for f in data["findings"] if f["type"] == "unmatched-number")
    assert unmatched["number"] == "0.99" and unmatched["cites"] == ["results/S01.csv"]
    assert (tmp_path / ".rh" / "MANUSCRIPT.md").read_text() == before  # never rewrites


def test_verify_strict_is_the_gate_for_missing_evidence(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    _manuscript(tmp_path, "## Results\n\nA claim with no evidence line.\n")
    capsys.readouterr()
    # advisory without --strict
    assert run(["--root", root, "verify"]) == 0
    assert "no `evidence:` line" in capsys.readouterr().out
    assert run(["--root", root, "verify", "--strict"]) == 1
    # nothing to check is not a failure
    (tmp_path / ".rh" / "MANUSCRIPT.md").unlink()
    capsys.readouterr()
    assert run(["--root", root, "verify", "--strict", "--json"]) == 0
    assert "nothing to verify" in payload(capsys.readouterr().out, "{")["message"]


def test_phase_eight_gate_names_verify(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    capsys.readouterr()
    assert run(["--root", root, "tasks", "phase", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert "rh verify --strict" in tasks.phase_exit(8)
    assert "rh verify --strict" in json.dumps(tasks.PHASE_EXIT)
    assert data["phase"] == 0


def _env_with_inputs(inputs: list[dict], environment: list[dict] | None = None) -> dict:
    env = config.deep_merge(config.DEFAULT_ENV, {})
    env["project"]["inputs"] = inputs
    if environment is not None:
        env["project"]["environment"] = environment
    return env


def test_project_inputs_require_a_state_and_a_source():
    ok = _env_with_inputs(
        [
            {
                "name": "power",
                "value": "12 mW",
                "state": "confirmed",
                "who": "the user",
                "when": "2026-01-01",
            },
            {"name": "responsivity", "value": "0.4 A/W", "state": "assumed"},
        ],
        environment=[{"name": "numpy", "version": "2.3"}],
    )
    assert config.validate(ok) == []
    # a legacy environment entry reads as confirmed
    assert config.assumed_inputs(ok) == [ok["project"]["inputs"][1]]

    no_source = _env_with_inputs(
        [{"name": "power", "value": "12 mW", "state": "confirmed"}]
    )
    assert any("without who/when" in p for p in config.validate(no_source))
    bad_state = _env_with_inputs(
        [{"name": "power", "value": "12 mW", "state": "maybe"}]
    )
    assert any(
        "state must be confirmed or assumed" in p for p in config.validate(bad_state)
    )
    no_value = _env_with_inputs([{"name": "power", "state": "assumed"}])
    assert any("has no value" in p for p in config.validate(no_value))


def test_env_show_marks_assumed_inputs(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            'project.inputs=[{"name":"laser power","value":"12 mW","state":"assumed"},'
            '{"name":"responsivity","value":"0.4 A/W","state":"assumed"},'
            '{"name":"gain","value":"0.42","state":"confirmed","who":"the user","when":"2026-01-01"}]',
        ]
    )
    capsys.readouterr()
    assert run(["--root", root, "env", "show"]) == 0
    out = capsys.readouterr().out
    assert "⚠ assumed" in out and "✓ confirmed" in out
    assert "2 of 3 assumed" in out
    assert run(["--root", root, "env", "show", "--json"]) == 0
    env = payload(capsys.readouterr().out, "{")
    assert len(env["project"]["inputs"]) == 3
    assert len(config.assumed_inputs(env)) == 2


def test_assumed_inputs_warn_until_waived(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            'project.inputs=[{"name":"laser power","value":"12 mW","state":"assumed"}]',
        ]
    )
    capsys.readouterr()
    assert run(["--root", root, "status"]) == 0
    assert "assumed input" in capsys.readouterr().out
    assert run(["--root", root, "tasks", "phase"]) == 0
    assert "assumed input" in capsys.readouterr().out
    # a rule-16 waiver silences the warning and leaves the entry assumed
    (tmp_path / ".rh" / "STATUS.md").write_text(
        _status_header(5, waivers="- rule 16: datasheet value\n")
    )
    capsys.readouterr()
    assert run(["--root", root, "status"]) == 0
    assert "assumed input" not in capsys.readouterr().out
    assert config.assumed_inputs(config.load_env(tmp_path))[0]["name"] == "laser power"


def test_tasks_phase_show_set_and_gates(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    store = tasks.TaskStore(tmp_path)
    capsys.readouterr()
    # show: the current phase, its exit gate and whether the gate is met
    assert run(["--root", root, "tasks", "phase", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["phase"] == 0 and data["phase_name"].startswith("0 CONFIG")
    assert "env.json" in data["exit_gate"]
    # forward past unmet hard gates: refused, store untouched
    assert run(["--root", root, "tasks", "phase", "6"]) == 1
    assert store.current_phase() == 0
    # a phase with no hard prerequisite advances, with the waiver warning
    assert run(["--root", root, "tasks", "phase", "4"]) == 0
    assert "waiver" in capsys.readouterr().err
    assert store.current_phase() == 4
    # forced advance records the force in JSON
    assert run(["--root", root, "tasks", "phase", "6", "--force", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["forced"] is True and data["phase"] == 6
    assert store.current_phase() == 6


def test_top_level_phase_command_is_removed(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    capsys.readouterr()
    assert run(["--root", root, "phase", "5"]) == 2
    assert tasks.TaskStore(tmp_path).current_phase() == 0


def test_handoff_is_authored_not_generated(tmp_path, capsys):
    """init leaves it empty; `rh handoff` shows it and never packs STATUS/PLAN."""
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    handoff = tmp_path / ".rh" / "HANDOFF.md"
    assert handoff.exists() and handoff.read_text() == ""
    handoff.write_text("# Handoff\n\n## Next session\n- run S07 first\n")
    capsys.readouterr()
    assert run(["--root", root, "handoff", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["pending"] is True and "run S07 first" in data["text"]
    assert handoff.read_text().strip()  # shown, not overwritten with a generated pack
    assert run(["--root", root, "handoff", "--clear"]) == 0
    assert handoff.read_text() == ""


def test_resume_reads_handoff_only_when_written(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.cli=sh",
            'agents.roles.orchestrator={"provider":"x","model":"m"}',
        ]
    )
    capsys.readouterr()
    assert run(["--root", root, "resume", "--dry-run", "--json"]) == 0
    assert "rh handoff --clear" not in payload(capsys.readouterr().out, "{")["prompt"]
    (tmp_path / ".rh" / "HANDOFF.md").write_text("- finish S07\n")
    capsys.readouterr()
    assert run(["--root", root, "resume", "--dry-run", "--json"]) == 0
    prompt = payload(capsys.readouterr().out, "{")["prompt"]
    assert (
        "rh handoff --clear" in prompt
        and "instructions the last session left" in prompt
    )


def test_spawn_pane_name_is_the_agent_name(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "project.name=Optics Lab",
            "agents.commands.researcher=pi --model {model} --system-prompt-file {agent_file} {prompt}",
            "agents.spawn=tmux new-window -n {agent_name} -c {root} {command}",
        ]
    )
    capsys.readouterr()
    assert (
        run(["--root", root, "spawn", "researcher", "do S01", "--dry-run", "--json"])
        == 0
    )
    data = payload(capsys.readouterr().out, "{")
    assert data["command"].startswith("tmux new-window -n rh-optics-lab-RES-1 ")
    assert "rh-optics-lab-RES-1" in data["prompt"]


def test_spawn_resolves_the_backend_template(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "project.name=Fiber Noise",
            "agents.backend=tmux",
            "agents.commands.researcher=pi --model {model} {prompt}",
        ]
    )
    capsys.readouterr()
    assert (
        run(["--root", root, "spawn", "researcher", "go", "--dry-run", "--json"]) == 0
    )
    data = payload(capsys.readouterr().out, "{")
    assert data["mode"] == "pane"
    assert data["command"].startswith("tmux new-window -n rh-fiber-noise-RES-1 ")
    assert data["spawn_source"] == "backends.tmux"


def test_agents_spawn_wins_over_the_backend_template(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.backend=tmux",
            "agents.commands.researcher=pi --model {model} {prompt}",
            "agents.spawn=my-pane {command}",
        ]
    )
    capsys.readouterr()
    assert (
        run(["--root", root, "spawn", "researcher", "go", "--dry-run", "--json"]) == 0
    )
    data = payload(capsys.readouterr().out, "{")
    assert data["command"].startswith("my-pane ")
    assert data["spawn_source"] == "agents.spawn"


def test_spawn_without_a_backend_is_a_background_process(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.backend=none",
            "agents.commands.researcher=pi --model {model} {prompt}",
        ]
    )
    capsys.readouterr()
    assert (
        run(["--root", root, "spawn", "researcher", "go", "--dry-run", "--json"]) == 0
    )
    data = payload(capsys.readouterr().out, "{")
    assert data["mode"] == "background"
    assert data["log"].endswith(".log") and "/.rh/logs/" in data["log"]
    assert not (
        tmp_path / ".rh" / "logs" / "spawns.jsonl"
    ).exists()  # dry run records nothing


def test_unknown_pane_placeholder_is_reported(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.commands.researcher=pi --model {model} {prompt}",
            "agents.spawn=tmux new-window {nope} {command}",
        ]
    )
    capsys.readouterr()
    assert (
        run(["--root", root, "spawn", "researcher", "go", "--dry-run", "--json"]) == 0
    )
    data = payload(capsys.readouterr().out, "{")
    assert any("{nope}" in n for n in data["notes"])


def test_checklist_asks_for_the_purpose(tmp_path):
    run(["--root", str(tmp_path), "init", "--non-interactive"])
    data = checklist.build_checklist(tmp_path)
    item = next(i for i in data["items"] if i["id"] == "content-problem-purpose")
    assert item["status"] in ("pending", "later")


def test_agent_status_reports_state_and_legacy_rows(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "project.name=Optics Lab",
            "agents.commands.researcher=pi --model {model} {prompt}",
            "agents.spawn=true {command}",
        ]
    )
    assert run(["--root", root, "spawn", "researcher", "go"]) == 0
    name = json.loads(next((tmp_path / ".rh" / "agents").glob("*.json")).read_text())[
        "name"
    ]
    # a pre-change spawn record has no name: history, not an open agent
    f = tmp_path / ".rh" / "logs" / "spawns.jsonl"
    f.write_text(
        f.read_text()
        + json.dumps({"role": "writer", "pid": None, "mode": "pane", "ts": "t"})
        + "\n"
    )
    capsys.readouterr()
    assert run(["--root", root, "agent", "status", "--json"]) == 0
    rows = payload(capsys.readouterr().out, "[")
    mine = next(r for r in rows if r.get("name") == name)
    assert mine["state"] == "open" and mine["report"] == f".rh/reports/{name}.md"
    assert any(r.get("state") == "unrecorded" for r in rows)
    assert run(["--root", root, "agent", "status"]) == 0
    out = capsys.readouterr().out
    assert f".rh/reports/{name}.md" in out
    assert "Spawn history without a state file" in out


def test_agent_done_refuses_without_a_report(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "project.name=Optics Lab",
            "agents.commands.researcher=pi --model {model} {prompt}",
            "agents.spawn=true {command}",
        ]
    )
    run(["--root", root, "spawn", "researcher", "go"])
    name = json.loads(next((tmp_path / ".rh" / "agents").glob("*.json")).read_text())[
        "name"
    ]
    capsys.readouterr()
    # no report file: refuses and leaves the agent open
    assert run(["--root", root, "agent", "done", name]) == 1
    err = capsys.readouterr().err
    assert ".rh/reports/" in err and "closed" in err
    rec = agentstate.load(tmp_path, name)
    assert rec is not None and rec["state"] == "open"
    # empty report is not an answer either
    (tmp_path / ".rh" / "reports" / f"{name}.md").write_text("")
    assert run(["--root", root, "agent", "done", name]) == 1
    rec = agentstate.load(tmp_path, name)
    assert rec is not None and rec["state"] == "open"


def test_agent_done_records_the_report(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "project.name=Optics Lab",
            "agents.commands.researcher=pi --model {model} {prompt}",
            "agents.spawn=true {command}",
        ]
    )
    run(["--root", root, "spawn", "researcher", "go"])
    name = json.loads(next((tmp_path / ".rh" / "agents").glob("*.json")).read_text())[
        "name"
    ]
    report = tmp_path / ".rh" / "reports" / f"{name}.md"
    report.write_text("# Report\n- S01 done, evidence: results/S01.csv = 0.42\n")
    capsys.readouterr()
    assert (
        run(["--root", root, "agent", "done", name, "--outcome", "ok", "--json"]) == 0
    )
    rec = json.loads(capsys.readouterr().out)
    assert rec["state"] == "done" and rec["outcome"] == "ok"
    assert rec["report"] == f".rh/reports/{name}.md"
    assert agentstate.open_names(tmp_path) == []


def test_agent_done_closed_needs_no_report(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.commands.researcher=pi --model {model} {prompt}",
            "agents.spawn=true {command}",
        ]
    )
    run(["--root", root, "spawn", "researcher", "go"])
    name = json.loads(next((tmp_path / ".rh" / "agents").glob("*.json")).read_text())[
        "name"
    ]
    capsys.readouterr()
    assert run(["--root", root, "agent", "done", name, "--outcome", "closed"]) == 0
    rec = agentstate.load(tmp_path, name)
    assert rec is not None and rec["state"] == "closed"
    # an unknown name is refused, not invented
    assert run(["--root", root, "agent", "done", "rh-nope"]) == 1
    assert "no agent named" in capsys.readouterr().err


def test_agent_done_pushes_one_line_to_the_orchestrator(tmp_path, capsys):
    """`rh agent done` writes the state file AND notifies the recorded pane."""
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "project.name=Optics Lab",
            "agents.commands.researcher=pi --model {model} {prompt}",
            "agents.spawn=true {command}",
            "agents.notify=printf %s {message} > {root}/note.txt",
        ]
    )
    run(["--root", root, "spawn", "researcher", "go"])
    name = json.loads(next((tmp_path / ".rh" / "agents").glob("*.json")).read_text())[
        "name"
    ]
    (tmp_path / ".rh" / "reports" / f"{name}.md").write_text("done\n")
    (tmp_path / ".rh" / "orchestrator.json").write_text(
        json.dumps({"backend": "herdr", "pane": "w1:p2", "session": ""})
    )
    capsys.readouterr()
    assert run(["--root", root, "agent", "done", name, "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["state"] == "done"
    assert data["notify"]["sent"] is True and data["notify"]["via"] == "agents.notify"
    note = (tmp_path / "note.txt").read_text()
    assert note == f"{name} has completed its work."


def test_agent_done_skips_the_push_when_the_orchestrator_is_the_caller(
    tmp_path, capsys, monkeypatch
):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.commands.researcher=pi --model {model} {prompt}",
            "agents.spawn=true {command}",
            "agents.notify=printf %s {message} > {root}/note.txt",
        ]
    )
    run(["--root", root, "spawn", "researcher", "go"])
    name = json.loads(next((tmp_path / ".rh" / "agents").glob("*.json")).read_text())[
        "name"
    ]
    (tmp_path / ".rh" / "reports" / f"{name}.md").write_text("done\n")
    (tmp_path / ".rh" / "orchestrator.json").write_text(
        json.dumps({"backend": "tuios", "pane": "pane-7", "session": "s"})
    )
    monkeypatch.delenv("HERDR_PANE_ID", raising=False)
    monkeypatch.setenv(
        "TUIOS_PANE_ID", "pane-7"
    )  # the orchestrator itself called close
    capsys.readouterr()
    assert run(["--root", root, "agent", "done", name, "--outcome", "closed"]) == 0
    assert not (tmp_path / "note.txt").exists()
    assert "Orchestrator is the caller" in capsys.readouterr().out


def test_detached_agent_pushes_despite_the_inherited_pane(
    tmp_path, capsys, monkeypatch
):
    """A background agent inherits the Orchestrator's pane env; RH_AGENT says it is not the caller."""
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.commands.researcher=pi --model {model} {prompt}",
            "agents.spawn=true {command}",
            "agents.notify=printf %s {message} > {root}/note.txt",
        ]
    )
    run(["--root", root, "spawn", "researcher", "go"])
    name = json.loads(next((tmp_path / ".rh" / "agents").glob("*.json")).read_text())[
        "name"
    ]
    (tmp_path / ".rh" / "reports" / f"{name}.md").write_text("done\n")
    (tmp_path / ".rh" / "orchestrator.json").write_text(
        json.dumps({"backend": "tuios", "pane": "pane-7", "session": "s"})
    )
    monkeypatch.delenv("HERDR_PANE_ID", raising=False)
    monkeypatch.setenv("TUIOS_PANE_ID", "pane-7")  # inherited, same as the orchestrator
    monkeypatch.setenv("RH_AGENT", name)  # but this process is the agent
    capsys.readouterr()
    assert run(["--root", root, "agent", "done", name, "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["notify"]["sent"] is True
    assert (tmp_path / "note.txt").exists()


def test_agent_done_refuses_a_notify_template_with_a_typo(tmp_path, capsys):
    """An unknown placeholder is a typo, not something to type into the pane."""
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.commands.researcher=pi --model {model} {prompt}",
            "agents.spawn=true {command}",
            "agents.notify=printf %s {nope} > {root}/note.txt",
        ]
    )
    run(["--root", root, "spawn", "researcher", "go"])
    name = json.loads(next((tmp_path / ".rh" / "agents").glob("*.json")).read_text())[
        "name"
    ]
    (tmp_path / ".rh" / "reports" / f"{name}.md").write_text("done\n")
    (tmp_path / ".rh" / "orchestrator.json").write_text(
        json.dumps({"backend": "herdr", "pane": "w1:p2", "session": ""})
    )
    capsys.readouterr()
    assert run(["--root", root, "agent", "done", name, "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["notify"]["sent"] is False
    assert "unknown placeholder" in data["notify"]["detail"]
    assert not (tmp_path / "note.txt").exists()


def test_resume_records_the_backend_pane(tmp_path, monkeypatch):
    (tmp_path / ".rh").mkdir()
    monkeypatch.setenv("HERDR_PANE_ID", "w1:p2")
    monkeypatch.setenv("HERDR_SESSION", "lab")
    addr = notify.record(tmp_path)
    assert addr is not None and addr["backend"] == "herdr" and addr["pane"] == "w1:p2"
    loaded = notify.load(tmp_path)
    assert loaded is not None and loaded["session"] == "lab"
    notify.clear(tmp_path)
    assert notify.load(tmp_path) is None


def test_resume_records_the_configured_backends_address(tmp_path, monkeypatch):
    """tuios sets HERDR_PANE_ID too (herdr-in-tuios); the tuios backend must win."""
    (tmp_path / ".rh").mkdir()
    monkeypatch.setenv("HERDR_PANE_ID", "w1:p2")
    monkeypatch.setenv("TUIOS_PANE_ID", "82c565ca-efd6-466d-994c-53979c3416ff")
    monkeypatch.setenv("TUIOS_SESSION", "session-0")
    env = config.deep_merge(
        config.DEFAULT_ENV, {"agents": {"backend": "tuios", "notify": ""}}
    )
    addr = notify.record(tmp_path, env)
    assert (
        addr is not None and addr["backend"] == "tuios" and addr["pane"] == "82c565ca"
    )
    assert addr["session"] == "session-0"
    template, source = notify.resolve_template(env, "tuios")
    assert source == "backends.tuios.notify" and "-w {orchestrator}" in template


def test_stale_recorded_backend_is_refused_not_misdirected(tmp_path):
    (tmp_path / ".rh").mkdir()
    (tmp_path / ".rh" / "orchestrator.json").write_text(
        json.dumps({"backend": "herdr", "pane": "w1:p2", "session": ""})
    )
    env = config.deep_merge(
        config.DEFAULT_ENV, {"agents": {"backend": "tuios", "notify": ""}}
    )
    note = notify.send(tmp_path, env, {"name": "RES-1", "outcome": "ok"})
    assert note["sent"] is False
    assert "agents.backend is tuios" in note["detail"]
    assert "re-run `rh resume`" in note["detail"]


def test_completion_message_names_work_not_a_report():
    assert notify.message({"name": "RES-1", "outcome": "ok"}) == (
        "RES-1 has completed its work."
    )
    assert "blocked" in notify.message({"name": "RES-1", "outcome": "blocked"})


def test_agent_done_finds_a_name_case_insensitively(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.commands.researcher=pi --model {model} {prompt}",
            "agents.spawn=true {command}",
        ]
    )
    run(["--root", root, "spawn", "researcher", "go"])
    name = json.loads(next((tmp_path / ".rh" / "agents").glob("*.json")).read_text())[
        "name"
    ]
    (tmp_path / ".rh" / "reports" / f"{name}.md").write_text("done\n")
    capsys.readouterr()
    assert run(["--root", root, "agent", "done", name.lower(), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["name"] == name and data["state"] == "done"


def test_agent_wait_returns_when_the_marker_lands(tmp_path, capsys):
    import threading

    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "project.name=Optics Lab",
            "agents.commands.researcher=pi --model {model} {prompt}",
            "agents.spawn=true {command}",
        ]
    )
    run(["--root", root, "spawn", "researcher", "go"])
    name = json.loads(next((tmp_path / ".rh" / "agents").glob("*.json")).read_text())[
        "name"
    ]
    report = tmp_path / ".rh" / "reports" / f"{name}.md"
    report.write_text("done\n")

    def finish():
        agentstate.mark_done(tmp_path, name, outcome="ok")

    timer = threading.Timer(0.3, finish)
    timer.start()
    capsys.readouterr()
    try:
        assert (
            run(["--root", root, "agent", "wait", "--name", name, "--timeout", "10"])
            == 0
        )
    finally:
        timer.cancel()
    out = capsys.readouterr().out
    assert name in out and "done" in out and f".rh/reports/{name}.md" in out


def test_agent_wait_times_out_and_names_the_open_agents(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "project.name=Optics Lab",
            "agents.count=4",
            "agents.commands.researcher=pi --model {model} {prompt}",
            "agents.spawn=true {command}",
        ]
    )
    for role in ("researcher", "critique"):
        run(
            [
                "--root",
                root,
                "env",
                "set",
                f"agents.commands.{role}=pi --model {{model}} {{prompt}}",
            ]
        )
        run(["--root", root, "spawn", role, "go"])
    capsys.readouterr()
    assert run(["--root", root, "agent", "wait", "--timeout", "1"]) == 1
    err = capsys.readouterr().err
    assert "timed out" in err and "rh-optics-lab-RES-1" in err
    assert "rh-optics-lab-CRI-1" in err
    assert run(["--root", root, "agent", "wait", "--name", "rh-nope"]) == 2


def test_agent_info_missing_role_exits_zero(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / ".rh" / "agents" / "reviewer.md").unlink()
    capsys.readouterr()
    assert run(["--root", root, "agent", "info", "reviewer"]) == 0
    assert "rh agent write reviewer" in capsys.readouterr().out


def test_failed_pane_command_is_reported_and_recorded(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.commands.researcher=pi --model {model} {prompt}",
            "agents.spawn=false {command}",
        ]
    )
    capsys.readouterr()
    assert run(["--root", root, "spawn", "researcher", "go"]) == 0
    out = capsys.readouterr().out
    assert "pane command failed" in out
    recs = [
        json.loads(line)
        for line in (tmp_path / ".rh" / "logs" / "spawns.jsonl")
        .read_text()
        .splitlines()
    ]
    assert recs[-1]["mode"] == "pane" and recs[-1]["source"] == "agents.spawn"


def test_pane_spawns_count_and_done_frees_the_budget(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.count=1",
            "agents.commands.researcher=pi --model {model} {prompt}",
            "agents.spawn=true {command}",
        ]
    )
    run(["--root", root, "spawn", "researcher", "go"])
    capsys.readouterr()
    assert spawn.running_count(tmp_path) == 1
    # a pane agent now occupies the budget — the refusal names it
    assert run(["--root", root, "spawn", "researcher", "go again", "--dry-run"]) == 1
    err = capsys.readouterr().err
    name = json.loads(next((tmp_path / ".rh" / "agents").glob("*.json")).read_text())[
        "name"
    ]
    assert name in err and "open" in err
    assert run(["--root", root, "agent", "done", name, "--outcome", "closed"]) == 0
    capsys.readouterr()
    assert spawn.running_count(tmp_path) == 0
    assert run(["--root", root, "spawn", "researcher", "go again", "--dry-run"]) == 0


def test_agent_status_empty(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    capsys.readouterr()
    assert run(["--root", root, "agent", "status", "--json"]) == 0
    assert payload(capsys.readouterr().out, "[") == []


def test_budget_enforcement(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.count=1",
            "agents.commands.researcher=pi --model {model} --system-prompt-file {agent_file} --prompt-file {prompt_file}",
        ]
    )
    # pre-seed one alive entry
    import json as _json
    import os

    f = tmp_path / ".rh" / "logs" / "spawns.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(
        _json.dumps(
            {
                "role": "researcher",
                "pid": os.getpid(),
                "mode": "background",
                "model": "m",
                "source": "x",
                "ts": "t",
            }
        )
        + "\n"
    )
    capsys.readouterr()
    assert run(["--root", root, "spawn", "researcher", "do S01", "--dry-run"]) == 1
    assert "agents.count" in capsys.readouterr().err
    assert (
        run(["--root", root, "spawn", "researcher", "do S01", "--dry-run", "--force"])
        == 0
    )


def test_init_fills_the_spawn_template_from_the_backend(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(["--root", root, "env", "set", "agents.backend=tuios"])
    capsys.readouterr()
    assert run(["--root", root, "init", "--non-interactive", "--force"]) == 0
    env = config.load_env(tmp_path)
    assert env["agents"]["spawn"] == config.load_backends()["tuios"]["spawn"]
    # a hand-written template survives a re-init
    run(["--root", root, "env", "set", "agents.spawn=my-pane {command}"])
    capsys.readouterr()
    assert run(["--root", root, "init", "--non-interactive", "--force"]) == 0
    assert config.load_env(tmp_path)["agents"]["spawn"] == "my-pane {command}"


def test_doctor_reports_a_missing_backend_binary(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    # `sh` exists everywhere; the harness binary itself is not what this tests
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.backend=tmux",
            "agents.commands.researcher=sh {agent_file} {prompt}",
        ]
    )
    capsys.readouterr()
    tmux = bool(shutil.which("tmux"))
    assert run(["--root", root, "doctor", "--json"]) == (0 if tmux else 1)
    checks = {c["id"]: c for c in payload(capsys.readouterr().out, "{")["checks"]}
    assert checks["backend"]["ok"] is tmux  # reports disk truth, not a guess
    run(["--root", root, "env", "set", "agents.backend=herdr"])
    herdr = bool(shutil.which("herdr"))
    capsys.readouterr()
    assert run(["--root", root, "doctor", "--json"]) == (0 if herdr else 1)
    checks = {c["id"]: c for c in payload(capsys.readouterr().out, "{")["checks"]}
    assert checks["backend"]["ok"] is herdr
    if not herdr:
        assert "herdr" in checks["backend"]["detail"]


def test_background_spawn_is_recorded_and_budgeted(tmp_path, capsys):
    """A real spawn must land in spawns.jsonl, or `rh agent status` and the
    agents.count budget are dead weight."""
    import json as _json
    import os
    import signal

    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(["--root", root, "agent", "write", "researcher"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.count=1",
            "agents.commands.researcher=/bin/sh -c 'sleep 30'",
        ]
    )
    capsys.readouterr()
    assert run(["--root", root, "spawn", "researcher", "do S01"]) == 0
    recs = [
        _json.loads(l)
        for l in (tmp_path / ".rh" / "logs" / "spawns.jsonl").read_text().splitlines()
    ]
    assert (
        recs and recs[-1]["role"] == "researcher" and recs[-1]["mode"] == "background"
    )
    pid = recs[-1]["pid"]
    try:
        assert spawn.running_count(tmp_path) == 1
        capsys.readouterr()
        assert run(["--root", root, "spawn", "researcher", "do S02"]) == 1
        assert "agents.count" in capsys.readouterr().err
        assert run(["--root", root, "agent", "status", "--json"]) == 0
        assert payload(capsys.readouterr().out, "[")[-1]["pid"] == pid
    finally:
        os.kill(pid, signal.SIGTERM)


def test_init_is_non_destructive_without_force(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / ".rh" / "env.json").write_text("sentinel")
    capsys.readouterr()
    assert run(["--root", root, "init", "--non-interactive"]) == 1
    assert "refusing to overwrite" in capsys.readouterr().err
    assert (tmp_path / ".rh" / "env.json").read_text() == "sentinel"


def test_init_force_archives_to_bak(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / ".rh" / "env.json").write_text("sentinel")
    capsys.readouterr()
    assert run(["--root", root, "init", "--non-interactive", "--force"]) == 0
    baks = list((tmp_path / ".rh" / ".bak").rglob("env.json"))
    assert baks and baks[0].read_text() == "sentinel"


def test_init_dry_run_writes_nothing(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--dry-run", "--json"])
    data = payload(capsys.readouterr().out, "{")
    assert data["dry_run"] is True
    assert not (tmp_path / ".rh").exists()


def test_init_never_touches_existing_plan(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    plan = tmp_path / "PLAN.md"
    plan.write_text("### S01 — user plan\n")
    capsys.readouterr()
    assert run(["--root", root, "init", "--non-interactive", "--force"]) == 0
    assert plan.read_text() == "### S01 — user plan\n"
    out = capsys.readouterr().out
    assert "PLAN.md already exists" in out


def test_init_questionnaire_skips_are_orchestrator_job(tmp_path):
    # stdin not a tty (pytest) → the questionnaire is skipped without asking
    root = str(tmp_path)
    assert run(["--root", root, "init"]) == 0
    assert (tmp_path / ".rh").is_dir()


def test_init_questionnaire_skip_writes_nothing(tmp_path, capsys, monkeypatch):
    """`s` means skip: the key is left alone, not written as the string "s"."""
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.backend=tuios",
            "agents.cli=pi",
            "agents.skills=research-helper,tuios",
        ]
    )
    before = config.load_env(tmp_path)
    capsys.readouterr()
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda *a: "s")
    assert run(["--root", root, "init", "--force"]) == 0
    after = config.load_env(tmp_path)
    assert after["project"]["name"] == tmp_path.name
    assert after["agents"]["backend"] == "tuios"
    assert after["agents"]["cli"] == "pi"
    assert after["agents"]["skills"] == before["agents"]["skills"]
    assert after["agents"]["skills"] != ["s"]
    assert after["agents"]["backend"] != "s" and after["agents"]["split"] != "s"
    assert not config.validate(after)


def test_init_questionnaire_enter_keeps_existing_config(tmp_path, capsys, monkeypatch):
    """Defaults come from ENV.md, so Enter never downgrades a configured project."""
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.count=3",
            "agents.backend=tuios",
            "agents.cli=pi",
            "agents.skills=research-helper,tuios",
            "agents.split=vertical",
        ]
    )
    capsys.readouterr()
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda *a: "")
    assert run(["--root", root, "init", "--force"]) == 0
    env = config.load_env(tmp_path)
    assert env["project"]["name"] == tmp_path.name
    assert env["agents"]["count"] == 3
    assert env["agents"]["backend"] == "tuios"
    assert env["agents"]["cli"] == "pi"
    assert env["agents"]["skills"] == ["research-helper", "tuios"]
    assert env["agents"]["split"] == "vertical"


def test_init_questionnaire_ctrl_c_stops_asking(tmp_path, capsys, monkeypatch):
    calls = {"n": 0}

    def fake_input(*a):
        calls["n"] += 1
        if calls["n"] == 1:
            return "demo"
        raise KeyboardInterrupt

    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", fake_input)
    assert run(["--root", str(tmp_path), "init"]) == 0
    assert config.load_env(tmp_path)["project"]["name"] == "demo"
    assert calls["n"] == 2  # Ctrl-C ends the questionnaire, it does not continue it


def test_old_project_slug_key_is_read_as_name(tmp_path, capsys):
    """env.json written before the rename still reports its project name."""
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / ".rh" / "env.json").write_text('{"project": {"slug": "old-name"}}\n')
    capsys.readouterr()
    assert run(["--root", root, "status", "--json"]) == 0
    assert payload(capsys.readouterr().out, "{")["name"] == "old-name"
    # a write migrates the key in place
    run(["--root", root, "env", "set", "agents.count=2"])
    text = (tmp_path / ".rh" / "env.json").read_text()
    assert "project.slug" not in text
    assert "old-name" in text


def test_init_clean_archives_the_whole_rh_dir_first(tmp_path, capsys):
    """--clean must never delete what it could not archive (logs, notes, config)."""
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / ".rh" / "logs" / "2026-01-01-x.md").write_text("# event log\n")
    (tmp_path / ".rh" / "env.json").write_text('{"project": {"name": "keep"}}\n')
    (tmp_path / ".rh" / "ENVIRONMENT.md").write_text("## Environment\n\n- keep 1.0\n")
    capsys.readouterr()
    assert run(["--root", root, "init", "--clean", "--non-interactive"]) == 0
    baks = list((tmp_path / ".rh" / ".bak").glob("*/env.json"))
    assert baks and "keep" in baks[0].read_text()
    assert list((tmp_path / ".rh" / ".bak").glob("*/logs/2026-01-01-x.md"))
    assert (tmp_path / ".rh" / "env.json").exists()  # recreated, not missing


def test_init_clean_force_archives_too(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / ".rh" / "logs" / "keep.md").write_text("log\n")
    capsys.readouterr()
    assert run(["--root", root, "init", "--clean", "--force", "--non-interactive"]) == 0
    assert list((tmp_path / ".rh" / ".bak").glob("*/logs/keep.md"))


def test_repeated_clean_keeps_earlier_archives(tmp_path, capsys):
    """Each --clean re-creates .rh/; the archives of earlier cleans must survive."""
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / ".rh" / "logs" / "one.md").write_text("1\n")
    capsys.readouterr()
    assert run(["--root", root, "init", "--clean", "--non-interactive"]) == 0
    (tmp_path / ".rh" / "logs" / "two.md").write_text("2\n")
    assert run(["--root", root, "init", "--clean", "--non-interactive"]) == 0
    logs = sorted(p.name for p in (tmp_path / ".rh" / ".bak").glob("*/logs/*.md"))
    assert "one.md" in logs and "two.md" in logs


def test_backups_in_the_same_second_do_not_overwrite(tmp_path, monkeypatch):
    class FixedDT:
        @staticmethod
        def now():
            return datetime(2026, 1, 2, 3, 4, 5)

    monkeypatch.setattr(paths, "datetime", FixedDT)
    f = tmp_path / "ENV.md"
    f.write_text("one")
    first = paths.backup_file(tmp_path, f)
    f.write_text("two")
    second = paths.backup_file(tmp_path, f)
    assert first != second
    assert first.read_text() == "one" and second.read_text() == "two"


def test_deep_merge_does_not_mutate_defaults(tmp_path):
    before = json.dumps(config.DEFAULT_ENV, sort_keys=True)
    env = config.load_env(tmp_path)  # no ENV.md → defaults
    config.set_nested(env, "agents.commands.coder", "pi {prompt}")
    assert json.dumps(config.DEFAULT_ENV, sort_keys=True) == before


def test_doctor_flags_missing_role_file_for_configured_role(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            'agents.roles.coder={"provider":"pi","model":"m1"}',
            "agents.commands.coder=sh --system-prompt-file {agent_file} --prompt-file {prompt_file}",
        ]
    )
    capsys.readouterr()
    assert run(["--root", root, "doctor", "--json"]) == 1
    ids = {c["id"]: c for c in payload(capsys.readouterr().out, "{")["checks"]}
    assert ids["role-file.coder"]["ok"] is False
    run(["--root", root, "agent", "write", "coder"])
    capsys.readouterr()
    assert run(["--root", root, "doctor", "--json"]) == 0


def test_checklist_future_phases_are_not_pending(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    capsys.readouterr()
    data = checklist.build_checklist(tmp_path)
    by_id = {i["id"]: i for i in data["items"]}
    assert by_id["phase-9"]["status"] == "later"
    assert data["pending"] == len(
        [i for i in data["items"] if i["status"] == "pending"]
    )


def test_checklist_accepts_bold_status_header(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    paths.artifact_path(tmp_path, "STATUS.md").write_text(
        "phase: **6 IMPLEMENT** | step: S05 | updated: 2026-11-06T06:40\n"
    )
    capsys.readouterr()
    by_id = {i["id"]: i for i in checklist.build_checklist(tmp_path)["items"]}
    assert by_id["content-status-header"]["status"] == "ok"


def test_checklist_reports_the_missing_header_part(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    # the header is a phase-5 artifact, so the project must have got there
    (tmp_path / ".rh" / "tasks.json").write_text(
        json.dumps({"version": 1, "project_name": "", "current_phase": 6, "tasks": []})
    )
    paths.artifact_path(tmp_path, "STATUS.md").write_text(
        "phase: 6 IMPLEMENT | step: S05\n"
    )
    capsys.readouterr()
    by_id = {i["id"]: i for i in checklist.build_checklist(tmp_path)["items"]}
    item = by_id["content-status-header"]
    assert item["status"] in ("pending", "later") and "updated" in item["detail"]


def test_checklist_flags_a_history_over_ten_entries(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / ".rh" / "tasks.json").write_text(
        json.dumps({"version": 1, "project_name": "", "current_phase": 6, "tasks": []})
    )
    entries = "".join(f"- 2026-11-06T06:{i:02d} S{i:02d} done\n" for i in range(14))
    paths.artifact_path(tmp_path, "STATUS.md").write_text(
        "phase: 6 IMPLEMENT | step: S14 | updated: 2026-11-06T07:00\n"
        "blockers: none\nhistory:\n" + entries
    )
    capsys.readouterr()
    item = {i["id"]: i for i in checklist.build_checklist(tmp_path)["items"]}[
        "content-status-history"
    ]
    assert item["status"] == "pending"
    assert (
        "14" in item["detail"]
        and "cap 10" in item["detail"]
        and ".rh/logs/" in item["detail"]
    )


def test_checklist_accepts_a_history_under_the_cap(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / ".rh" / "tasks.json").write_text(
        json.dumps({"version": 1, "project_name": "", "current_phase": 6, "tasks": []})
    )
    paths.artifact_path(tmp_path, "STATUS.md").write_text(
        "phase: 6 IMPLEMENT | step: S03 | updated: 2026-11-06T07:00\n"
        "## History\n- 2026-11-06T06:30 S03 done\n- 2026-11-06T06:10 S02 done\n"
        "- 2026-11-06T05:50 S01 done\n"
    )
    capsys.readouterr()
    by_id = {i["id"]: i for i in checklist.build_checklist(tmp_path)["items"]}
    assert by_id["content-status-history"]["status"] == "ok"
    assert by_id["content-status-history"]["detail"] == ""


def test_checklist_history_item_survives_a_status_without_history(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / ".rh" / "tasks.json").write_text(
        json.dumps({"version": 1, "project_name": "", "current_phase": 6, "tasks": []})
    )
    paths.artifact_path(tmp_path, "STATUS.md").write_text(
        "phase: 6 IMPLEMENT | step: S03 | updated: 2026-11-06T07:00\nblockers: none\n"
    )
    capsys.readouterr()
    by_id = {i["id"]: i for i in checklist.build_checklist(tmp_path)["items"]}
    assert by_id["content-status-history"]["status"] == "ok"


def test_dry_run_writes_no_prompt_files(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(["--root", root, "agent", "write", "researcher"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.commands.researcher=pi --system-prompt-file {agent_file} --prompt-file {prompt_file}",
            "agents.commands.orchestrator=pi --system-prompt-file {agent_file} --prompt-file {prompt_file}",
        ]
    )
    capsys.readouterr()
    assert run(["--root", root, "spawn", "researcher", "do it", "--dry-run"]) == 0
    assert run(["--root", root, "resume", "--dry-run"]) == 0
    assert not (tmp_path / ".rh" / "resume-prompt.md").exists()
    assert not list((tmp_path / ".rh" / "tmp").glob("spawn-*-prompt.md"))


def test_init_creates_role_files_and_orchestrator_checklist(tmp_path, capsys):
    """`rh init` leaves the orchestrator with a job description and a to-do list."""
    root = str(tmp_path)
    assert run(["--root", root, "init", "--non-interactive"]) == 0
    agents_dir = tmp_path / ".rh" / "agents"
    assert (agents_dir / "orchestrator.md").exists()
    assert {"orchestrator", "researcher", "critique", "reviewer"} <= {
        p.stem for p in agents_dir.glob("*.md")
    }
    text = (agents_dir / "orchestrator.md").read_text()
    assert "ORCHESTRATOR agent" in text and "May not: implement" in text

    checklist = tmp_path / ".rh" / "CHECKLIST.md"
    assert checklist.exists()
    body = checklist.read_text()
    assert "## Setup tasks" in body
    assert ".rh/ENVIRONMENT.md" in body  # ask the user for the environment
    assert "agents.commands" in body  # wire the launch commands
    assert "workflow.drawio" in body  # author it after the plan
    assert ".rh/workflow.mmd" in body  # the fallback source
    assert "[ ]" in body  # pending work is visible


def test_init_applies_the_chosen_harness_template(tmp_path, capsys, monkeypatch):
    """The harness answer from the questionnaire fills the launch commands."""
    answers = iter(
        ["", "", "", "", "", "", "", "pi", ""]
    )  # ..., harness = pi (deliverable question included)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda *a: next(answers))
    root = str(tmp_path)
    capsys.readouterr()
    assert run(["--root", root, "init"]) == 0
    env = config.load_env(tmp_path)
    assert env["agents"]["cli"] == "pi"
    cmd = env["agents"]["commands"]["orchestrator"]
    assert cmd.startswith("pi ") and "{agent_file}" in cmd and "{prompt}" in cmd
    assert "--append-system-prompt" in cmd  # append, never replace
    assert "--skill" not in cmd  # orchestrator needs every skill
    assert "--prompt-file" not in cmd and "--prompt-template" not in cmd
    # and the file is on disk for the next session
    assert (tmp_path / ".rh" / "agents" / "orchestrator.md").exists()
    # the orchestrator gets no skill restriction, so rh must not nag about it
    capsys.readouterr()
    assert run(["--root", root, "resume", "--dry-run", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["argv"][-1].startswith("Load the `research-helper` skill")
    assert not any("not restricted" in n for n in data["notes"])


def test_legacy_env_md_is_migrated_not_leaked(tmp_path, capsys):
    """An old .rh/ENV.md becomes env.json + ENVIRONMENT.md, and is archived."""
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / ".rh" / "env.json").unlink()
    (tmp_path / ".rh" / "ENV.md").write_text(
        '```json\n{"project": {"name": "legacy"}, "agents": {"count": 3}}\n```\n\n'
        "## Environment\n\n- meep 1.29.0\n"
    )
    capsys.readouterr()
    assert run(["--root", root, "status", "--json"]) == 0
    assert payload(capsys.readouterr().out, "{")["name"] == "legacy"
    assert (
        json.loads((tmp_path / ".rh" / "env.json").read_text())["agents"]["count"] == 3
    )
    assert "meep 1.29.0" in (tmp_path / ".rh" / "ENVIRONMENT.md").read_text()
    assert not (tmp_path / ".rh" / "ENV.md").exists()
    assert list((tmp_path / ".rh" / ".bak").rglob("ENV.md"))  # archived, never deleted


def test_checklist_write_refreshes_the_file(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    paths.artifact_path(tmp_path, "STATUS.md").write_text(
        "phase: 0 CONFIG | step: S01 | updated: now\n"
    )
    capsys.readouterr()
    dest, data = checklist.write_checklist(tmp_path)
    assert str(dest).endswith(".rh/CHECKLIST.md")
    assert "- [x]" in dest.read_text()


def test_resume_falls_back_to_the_role_file_when_no_template(tmp_path, capsys):
    """With only agents.cli set, the role file still reaches the harness."""
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.cli=sh",
            'agents.roles.orchestrator={"provider":"x","model":"m"}',
        ]
    )
    capsys.readouterr()
    assert run(["--root", root, "resume", "--dry-run", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["argv"][0] == "sh"
    assert "ORCHESTRATOR agent" in data["prompt"]
    assert "Load the `research-helper` skill" in data["prompt"]


def test_init_questionnaire_renders_shortcuts_and_q_finishes(
    tmp_path, capsys, monkeypatch
):
    """The wizard shows the keys; `q` finishes with the answers collected so far."""
    answers = iter(["demo", "q"])
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda *a: next(answers))
    root = str(tmp_path)
    capsys.readouterr()
    assert run(["--root", root, "init"]) == 0
    out = capsys.readouterr().out
    assert "keys" in out and "tab" in out and "ctrl-c" in out
    assert "1/9" in out
    env = config.load_env(tmp_path)
    assert env["project"]["name"] == "demo"
    assert env["agents"]["count"] == 1  # never asked: q stopped the cycle


def test_init_questionnaire_offers_papr_library(tmp_path, capsys, monkeypatch):
    """The PDF/arXiv question exists and its answer lands in literature.library."""
    answers = iter(["", "", "", "", "", "", "", "", "papr"])
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda *a: next(answers))
    root = str(tmp_path)
    capsys.readouterr()
    assert run(["--root", root, "init"]) == 0
    out = capsys.readouterr().out
    assert "papr" in out and "arXiv" in out
    assert config.load_env(tmp_path)["literature"]["library"] == "papr"
    assert run(["--root", root, "env", "show", "--json"]) == 0
    assert payload(capsys.readouterr().out, "{")["literature"]["library"] == "papr"


def test_init_questionnaire_other_accepts_a_custom_binary(
    tmp_path, capsys, monkeypatch
):
    """Choosing `other` opens a free-text prompt for a binary that is not detected."""
    answers = iter(["", "", "", "", "other", "mycli", "", "", "", ""])
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda *a: next(answers))
    root = str(tmp_path)
    capsys.readouterr()
    assert run(["--root", root, "init"]) == 0
    out = capsys.readouterr().out
    assert (
        "1)" in out and "other — type it" in out
    )  # numbered options, not free text only
    assert config.load_env(tmp_path)["agents"]["cli"] == "mycli"


def test_short_alias_tasks(tmp_path, capsys):
    """`rh -t` is `rh tasks`, flags included."""
    root = str(tmp_path)
    assert run(["--root", root, "init", "--non-interactive"]) == 0
    capsys.readouterr()
    assert run(["--root", root, "-t", "--json"]) == 0
    out = capsys.readouterr().out
    assert json.loads(out[out.index("{") :])["summary"]["total"] == 0


def test_short_alias_resume_matches_resume(tmp_path, capsys):
    root = str(tmp_path)
    assert run(["--root", root, "resume", "--dry-run"]) == 1  # no .rh/ yet
    plain = capsys.readouterr()
    assert run(["--root", root, "-r", "--dry-run"]) == 1
    aliased = capsys.readouterr()
    assert plain.err == aliased.err and plain.out == aliased.out


def test_global_options_work_on_both_sides(tmp_path, capsys):
    """--root/--json before or after the subcommand give the same single document."""
    root = str(tmp_path)
    assert run(["--root", root, "init", "--non-interactive"]) == 0
    capsys.readouterr()
    assert run(["--root", root, "tasks", "--json"]) == 0
    before = capsys.readouterr().out
    assert run(["tasks", "--root", root, "--json"]) == 0
    after = capsys.readouterr().out
    assert before == after
    assert before.strip().startswith("{") and before.strip().endswith("}")


def test_json_before_the_subcommand(tmp_path, capsys):
    root = str(tmp_path)
    assert run(["--root", root, "init", "--non-interactive"]) == 0
    capsys.readouterr()
    assert run(["--root", root, "--json", "status"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["initialized"] is True


ANSI = re.compile(r"\x1b\[[0-9;]*m")


def plain(text):
    """Help output carries ANSI when a terminal is detected (CI does); assert text."""
    return ANSI.sub("", text)


def test_bad_usage_falls_back_to_full_help(capsys):
    """A wrong command/flag shows the same text as `--help`, not just a usage line."""
    assert run(["nope"]) == 2
    out = capsys.readouterr()
    text = plain(out.out)
    assert out.err == ""  # no "error: invalid choice" line
    assert "usage: rh" in text.lower() and "init" in text and "handoff" in text


def test_help_and_version_exit_zero(capsys):
    assert run(["--help"]) == 0
    assert "init" in capsys.readouterr().out
    assert run(["--version"]) == 0
    assert "rh " in capsys.readouterr().out


def test_no_command_shows_help(capsys):
    assert run([]) == 2
    assert "usage: rh" in plain(capsys.readouterr().out).lower()


# --- board edits --------------------------------------------------------------


def test_board_writes_refuse_a_corrupt_file(tmp_path):
    """A hand edit with a typo must never be saved back as an empty board."""
    root = tmp_path
    run(["--root", str(root), "init", "--non-interactive"])
    board = root / ".rh" / "tasks.json"
    board.write_text("{not json")
    before = board.read_text()
    store = tasks.TaskStore(root)
    assert store.load()["tasks"] == [] and store.corrupt is True
    for mutate in (
        lambda: store.add("x", task_id="T-1"),
        lambda: store.set_state("T-1", "working"),
        lambda: store.set_phase(3),
        lambda: store.remove("T-1"),
        lambda: store.reorder("T-1", before="T-2"),
    ):
        with pytest.raises(ValueError):
            mutate()
        assert board.read_text() == before


def test_board_strict_load_rejects_bad_shape(tmp_path):
    root = tmp_path
    run(["--root", str(root), "init", "--non-interactive"])
    board = root / ".rh" / "tasks.json"
    for bad in (
        '{"tasks": "nope"}',
        '{"tasks": [{"title": "no id"}]}',
        '{"tasks": [{"id": "T-1"}, {"id": "T-1"}]}',
    ):
        board.write_text(bad)
        with pytest.raises(ValueError):
            tasks.TaskStore(root).load(strict=True)


def test_remove_cascades_and_guards(tmp_path):
    root = tmp_path
    run(["--root", str(root), "init", "--non-interactive"])
    store = tasks.TaskStore(root)
    store.add("parent", task_id="P", subtasks=["a", "b"])
    store.add("child", task_id="C")
    store.add("dependent", task_id="D", depends_on=["P"])

    # a dependency blocks removal until forced
    with pytest.raises(ValueError):
        store.remove("P")
    assert {t["id"] for t in store.list()} == {"P", "C", "D"}
    store.remove("P", force=True)
    assert {t["id"] for t in store.list()} == {"C", "D"}  # subtasks went with it

    # working work is refused, then removable on request
    store.add("live", task_id="W", state="working")
    with pytest.raises(ValueError):
        store.remove("W")
    store.remove("W", force=True)
    assert store.get("W") is None

    # a subtask removes alone; surviving ids are not renumbered
    store.add("steps", task_id="S", subtasks=["one", "two"])
    removed = store.remove("S.1")
    assert removed["parent"] == "S" and removed["subtask"] is True
    parent = store.get("S")
    assert parent is not None
    assert [s["id"] for s in parent["subtasks"]] == ["S.2"]
    with pytest.raises(KeyError):
        store.remove("nope")


def test_reorder_is_relative_and_stays_in_phase(tmp_path):
    root = tmp_path
    run(["--root", str(root), "init", "--non-interactive"])
    store = tasks.TaskStore(root)
    for tid in ("A", "B", "C"):
        store.add(tid, task_id=tid)
    store.reorder("C", before="A")
    assert [t["id"] for t in store.list()] == ["C", "A", "B"]
    store.reorder("C", after="B")
    assert [t["id"] for t in store.list()] == ["A", "B", "C"]

    store.add("other phase", task_id="X", phase=5)
    before = store.file.read_text()
    for call in (
        lambda: store.reorder("X", before="A"),  # cross-phase
        lambda: store.reorder("A", before="A"),  # self
        lambda: store.reorder("A"),  # neither
        lambda: store.reorder("A", before="B", after="C"),  # both
        lambda: store.reorder("A", before="nope"),  # unknown target
    ):
        with pytest.raises((ValueError, KeyError)):
            call()
        assert store.file.read_text() == before


# --- board commands -----------------------------------------------------------


def test_tasks_info_renders_every_field(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    assert (
        run(
            [
                "--root",
                root,
                "add",
                "task",
                "run the sim",
                "--id",
                "S01",
                "--phase",
                "6",
                "--owner",
                "researcher",
                "--deliverable",
                "results/s01.csv",
                "--verify",
                "pytest -q",
                "--depends-on",
                "S00",
                "--kind",
                "spike",
                "--subtask",
                "write input",
                "--subtask",
                "run",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert run(["--root", root, "tasks", "info", "S01", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["id"] == "S01" and data["verify"] == "pytest -q"
    assert data["depends_on"] == ["S00"] and len(data["subtasks"]) == 2
    assert run(["--root", root, "tasks", "info", "S01.2", "--json"]) == 0
    sub = payload(capsys.readouterr().out, "{")
    assert sub["parent"] == "S01" and sub["subtask"] is True
    assert run(["--root", root, "tasks", "info", "S01"]) == 0
    out = capsys.readouterr().out
    assert "deliverable" in out and "write input" in out
    assert run(["--root", root, "tasks", "info", "NOPE"]) == 1
    assert "NOPE" in capsys.readouterr().err


def test_tasks_rm_and_reorder_commands(tmp_path, capsys):
    root = str(tmp_path)
    board_file = tmp_path / ".rh" / "tasks.json"
    run(["--root", root, "init", "--non-interactive"])
    for tid in ("A", "B", "C"):
        run(["--root", root, "add", "task", tid, "--id", tid])
    assert run(["--root", root, "tasks", "reorder", "C", "--before", "A"]) == 0
    assert [t["id"] for t in json.loads(board_file.read_text())["tasks"]] == [
        "C",
        "A",
        "B",
    ]

    assert (
        run(["--root", root, "tasks", "reorder", "C", "--before", "A", "--after", "B"])
        == 1
    )
    run(["--root", root, "add", "task", "X", "--id", "X", "--phase", "5"])
    before = board_file.read_text()
    assert run(["--root", root, "tasks", "reorder", "X", "--before", "A"]) == 1
    assert board_file.read_text() == before

    run(["--root", root, "tasks", "set", "A", "working"])
    assert run(["--root", root, "tasks", "rm", "A"]) == 1
    assert run(["--root", root, "tasks", "rm", "A", "--force"]) == 0
    assert run(["--root", root, "tasks", "rm", "C"]) == 0
    assert [t["id"] for t in json.loads(board_file.read_text())["tasks"]] == ["B", "X"]


def test_corrupt_board_warns_on_reads(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    board = tmp_path / ".rh" / "tasks.json"
    board.write_text("{bad")
    capsys.readouterr()
    assert run(["--root", root, "tasks"]) == 0
    assert "tasks.json" in capsys.readouterr().err
    assert run(["--root", root, "status"]) == 0
    assert "tasks.json" in capsys.readouterr().err
    assert run(["--root", root, "tasks", "rm", "A"]) == 1
    assert "tasks.json" in capsys.readouterr().err


# --- version record + checklist ticks -----------------------------------------


def _line_with(path, needle):
    return next(line for line in path.read_text().splitlines() if needle in line)


def test_environment_notes_survive_a_non_utf8_file(tmp_path):
    (tmp_path / ".rh").mkdir()
    (tmp_path / ".rh" / "ENVIRONMENT.md").write_bytes(
        b"## Environment\n\n- rh 0.2.1 \xff\n"
    )
    assert "rh 0.2.1" in config.environment_notes(tmp_path)


def test_checklist_flags_a_stale_rh_version(tmp_path):
    root = tmp_path
    run(["--root", str(root), "init", "--non-interactive"])
    notes = root / ".rh" / "ENVIRONMENT.md"

    def item():
        return {i["id"]: i for i in checklist.build_checklist(root)["items"]}[
            "setup-rh-version"
        ]

    assert item()["status"] == "pending"
    notes.write_text(f"## Environment\n\n- rh {__version__} — CLI\n")
    assert item()["status"] == "ok" and item()["detail"] == ""
    notes.write_text("## Environment\n\n- rh 0.0.1 — CLI\n")
    stale = item()
    assert stale["status"] == "pending"
    assert "0.0.1" in stale["detail"] and __version__ in stale["detail"]


def test_checklist_keeps_manual_ticks(tmp_path):
    root = tmp_path
    run(["--root", str(root), "init", "--non-interactive"])
    path = root / ".rh" / "CHECKLIST.md"
    target = _line_with(path, "<!-- setup-rh-version pending -->")
    path.write_text(
        path.read_text().replace(target, target.replace("- [ ]", "- [x]", 1))
    )

    checklist.write_checklist(root)

    assert "- [x]" in _line_with(path, "<!-- setup-rh-version pending -->")
    # untouched pending items stay open, and a vanished item's tick is dropped
    assert "- [ ]" in _line_with(path, "<!-- setup-env-notes pending -->")
    path.write_text(
        path.read_text() + "\n- [x] Ghost item  (§9) <!-- ghost-item pending -->\n"
    )
    checklist.write_checklist(root)
    assert "ghost-item" not in path.read_text()


def test_checklist_generated_ticks_are_recomputed(tmp_path):
    root = tmp_path
    run(["--root", str(root), "init", "--non-interactive"])
    path = root / ".rh" / "CHECKLIST.md"
    assert "- [x]" in _line_with(path, "<!-- setup-config ok -->")

    (root / ".rh" / "env.json").write_text("{bad")
    checklist.write_checklist(root)

    # an ok tick came from the generator, so a regression shows unticked again
    assert "- [ ]" in _line_with(path, "<!-- setup-config pending -->")


def test_checklist_label_fallback_for_old_files(tmp_path):
    root = tmp_path
    run(["--root", str(root), "init", "--non-interactive"])
    item = {i["id"]: i for i in checklist.build_checklist(root)["items"]}[
        "setup-rh-version"
    ]
    path = root / ".rh" / "CHECKLIST.md"
    path.write_text(f"# old checklist\n\n- [x] {item['label']}  ({item['ref']})\n")

    checklist.write_checklist(root)

    assert "- [x]" in _line_with(path, "<!-- setup-rh-version pending -->")


def test_init_force_refreshes_untouched_generated_roles_only(tmp_path, capsys):
    """A generated file nobody edited is upgraded; a tailored one is kept."""
    import hashlib

    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    role = tmp_path / ".rh" / "agents" / "researcher.md"
    writer = tmp_path / ".rh" / "agents" / "writer.md"
    tailored = writer.read_text() + "\n- our own rule: keep me\n"
    writer.write_text(tailored)

    old = "# RESEARCHER agent\n\nRole: an older generated starter.\n"
    role.write_text(old)
    manifest_path = tmp_path / ".rh" / "agent-scaffolds.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["researcher"] = hashlib.sha256(old.encode()).hexdigest()
    manifest_path.write_text(json.dumps(manifest))
    capsys.readouterr()

    assert run(["--root", root, "init", "--non-interactive", "--force"]) == 0
    assert role.read_text() == agents.default_content("researcher")
    assert writer.read_text() == tailored
    assert list((tmp_path / ".rh" / ".bak").rglob("researcher.md"))  # archived first


def test_init_force_adds_the_chart_rules_to_a_tailored_graphiker(tmp_path, capsys):
    """A tailored Graphiker keeps every line and gains the new chart section."""
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    graphiker = tmp_path / ".rh" / "agents" / "graphiker.md"
    # a 0.2.6 tailored file: no reader-facing chart section yet
    old = graphiker.read_text()
    start = old.index(agents.GRAPHIKER_CHART_MARK)
    end = old.index("\n\nRules carried into every session:", start)
    old = old[:start] + old[end + 2 :]
    tailored = old + "\n- our own figure rule: keep me\n"
    graphiker.write_text(tailored)
    capsys.readouterr()

    assert run(["--root", root, "init", "--non-interactive", "--force"]) == 0
    text = graphiker.read_text()
    assert text.startswith(tailored)  # nothing removed or moved
    assert agents.GRAPHIKER_CHART_MARK in text  # the reader-facing chart rules
    assert text.count(agents.GRAPHIKER_CHART_MARK) == 1
    # a second upgrade does not append it again
    assert run(["--root", root, "init", "--non-interactive", "--force"]) == 0
    assert graphiker.read_text().count(agents.GRAPHIKER_CHART_MARK) == 1


def test_init_force_repairs_only_shipped_harness_commands(tmp_path, capsys):
    """0.2.6's pi template passed a bare --skill name; the upgrade fixes it."""
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    legacy = (
        "pi --model {model} --thinking {thinking} --skill {skills} "
        "--append-system-prompt {agent_file} {prompt}"
    )
    mine = "my-harness --model {model} {prompt}"
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.cli=pi",
            f"agents.commands.default={legacy}",
            f"agents.commands.researcher={mine}",
        ]
    )
    capsys.readouterr()

    assert run(["--root", root, "init", "--non-interactive", "--force"]) == 0
    env = config.load_env(tmp_path)
    shipped = config.load_harnesses()["pi"]["commands"]["default"]
    assert env["agents"]["commands"]["default"] == shipped
    assert "--skill" not in env["agents"]["commands"]["default"]
    assert env["agents"]["commands"]["researcher"] == mine


def test_init_force_upgrades_without_losing_project_state(tmp_path, capsys):
    root = tmp_path
    run(["--root", str(root), "init", "--non-interactive"])
    store = tasks.TaskStore(root)
    store.add("a", task_id="A")
    store.add("b", task_id="B")

    path = root / ".rh" / "CHECKLIST.md"
    line = _line_with(path, "<!-- setup-rh-version pending -->")
    path.write_text(path.read_text().replace(line, line.replace("- [ ]", "- [x]", 1)))

    notes = root / ".rh" / "ENVIRONMENT.md"
    notes_text = f"## Environment\n\n- rh {__version__} — CLI\n- custom 1.0\n"
    notes.write_text(notes_text)
    role = root / ".rh" / "agents" / "researcher.md"
    tailored = role.read_text() + "\n- tailored: keep me\n"
    role.write_text(tailored)
    # an older config: newer keys absent, project facts that must survive
    env_file = root / ".rh" / "env.json"
    raw = json.loads(env_file.read_text())
    raw["agents"].pop("notify", None)
    raw["agents"]["roles"].pop("graphiker", None)
    raw["project"].pop("manuscript", None)
    raw["project"]["name"] = "Keep Me"
    raw["project"]["environment"] = [{"name": "numpy", "version": "2.3.5"}]
    env_file.write_text(json.dumps(raw))
    (root / "results").mkdir(exist_ok=True)
    (root / "results" / "S01.csv").write_text("rmse\n0.42\n")
    capsys.readouterr()

    assert run(["--root", str(root), "init", "--non-interactive", "--force"]) == 0

    assert notes.read_text() == notes_text
    assert role.read_text() == tailored
    upgraded = json.loads(env_file.read_text())
    assert upgraded["project"]["name"] == "Keep Me"
    assert upgraded["project"]["environment"] == [{"name": "numpy", "version": "2.3.5"}]
    assert upgraded["project"]["manuscript"] == "markdown"
    assert upgraded["agents"]["notify"] == ""
    assert "graphiker" in upgraded["agents"]["roles"]
    assert (root / ".rh" / "agents" / "graphiker.md").exists()
    assert (root / "results" / "S01.csv").read_text() == "rmse\n0.42\n"
    assert "- [x]" in _line_with(path, "<!-- setup-rh-version ok -->")
    board = json.loads((root / ".rh" / "tasks.json").read_text())
    assert [t["id"] for t in board["tasks"]] == ["A", "B"]
    assert list((root / ".rh" / ".bak").rglob("tasks.json"))
    item = {i["id"]: i for i in checklist.build_checklist(root)["items"]}[
        "setup-rh-version"
    ]
    assert item["status"] == "ok"


def test_end_to_end_completion_contract_and_preflight(tmp_path, capsys):
    """One project: two agents of a role, one reports, the budget frees, preflight arbitrates."""
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "project.name=Optics Lab",
            "agents.count=2",
            "agents.commands.researcher=pi --model {model} --append-system-prompt {agent_file} {prompt}",
            "agents.commands.critique=pi --model {model} --append-system-prompt {agent_file} {prompt}",
            "agents.spawn=true {command}",
        ]
    )
    capsys.readouterr()

    # two agents of one role get their own name, brief and state file
    for _ in range(2):
        assert run(["--root", root, "spawn", "researcher", "do S01"]) == 0
    first = "rh-optics-lab-RES-1"
    second = "rh-optics-lab-RES-2"
    names = sorted(p.stem for p in (tmp_path / ".rh" / "agents").glob("*.json"))
    assert names == [first, second]
    briefs = sorted(p.stem for p in (tmp_path / ".rh" / "briefs").glob("*.md"))
    assert briefs == names
    # the budget is full: a third agent is refused and the message names them
    capsys.readouterr()
    assert run(["--root", root, "spawn", "critique", "review it"]) == 1
    err = capsys.readouterr().err
    assert first in err and second in err

    # the first agent reports; status and wait both read the file, not a pane
    report = tmp_path / ".rh" / "reports" / f"{first}.md"
    report.write_text("# Report\n- S01 done, gain 0.42, evidence: results/S01.csv\n")
    assert run(["--root", root, "agent", "done", first]) == 0
    capsys.readouterr()
    assert run(["--root", root, "agent", "status", "--json"]) == 0
    rows = payload(capsys.readouterr().out, "[")
    states = {r["name"]: r["state"] for r in rows if r.get("name")}
    assert states[first] == "done"
    assert states[second] == "open"
    assert (
        run(["--root", root, "agent", "wait", "--name", first, "--timeout", "1"]) == 0
    )
    assert "done" in capsys.readouterr().out
    # the freed slot takes the critique agent
    assert run(["--root", root, "spawn", "critique", "review it"]) == 0

    # preflight: consistent state is clean, a lying STATUS.md is named
    _all_artifacts(tmp_path, 5)
    (tmp_path / ".rh" / "STATUS.md").write_text(_status_header(5))
    capsys.readouterr()
    assert run(["--root", root, "preflight", "--json"]) == 0
    assert payload(capsys.readouterr().out, "{")["ok"] is True
    (tmp_path / ".rh" / "STATUS.md").write_text(_status_header(3))
    capsys.readouterr()
    assert run(["--root", root, "preflight", "--json"]) == 1
    data = payload(capsys.readouterr().out, "{")
    assert data["fix_first"] == "STATUS.md"
    assert any(f["id"] == "phase-disagreement" for f in data["findings"])


def test_graphiker_role_is_a_starter_with_the_picture_choice():
    """The Graphiker's knowledge is in its role file — which chart for which data."""
    assert "graphiker" in agents.STARTER_ROLES
    text = agents.default_content("graphiker")
    assert "Choosing the picture" in text
    for shape in ("contour", "heatmap", "line plot", "bar chart", "Mermaid", "SVG"):
        assert shape in text, shape
    assert "agents.commands.graphiker" in text
    assert "rh data add" in text
    # it draws with what the environment record names, never with what it finds
    assert ".rh/env.json" in text and "project.environment" in text
    assert ".rh/ENVIRONMENT.md" in text
    assert "never install one" in text
    # still a generalized starter: no project facts baked in
    for fact in ("papers/", "results/", "src/", "MANUSCRIPT.md", "phase 3"):
        assert fact not in text, fact


def test_init_writes_seven_roles_and_graphiker_is_listed(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    assert (tmp_path / ".rh" / "agents" / "graphiker.md").exists()
    capsys.readouterr()
    assert run(["--root", root, "agent", "list", "--json"]) == 0
    rows = payload(capsys.readouterr().out, "[")
    assert "graphiker" in {r["role"] for r in rows}


def test_subtasks_are_indented_under_their_task(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(
        [
            "--root",
            root,
            "add",
            "task",
            "main step",
            "--id",
            "S01",
            "--subtask",
            "profile one cell",
            "--subtask",
            "fit the curve",
        ]
    )
    run(["--root", root, "add", "task", "other step", "--id", "S02"])
    capsys.readouterr()
    assert run(["--root", root, "tasks"]) == 0
    lines = capsys.readouterr().out.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("S01"))
    assert "  ↳ S01.1" in lines[start + 1]
    assert "profile one cell" in lines[start + 1]
    assert "  ↳ S01.2" in lines[start + 2]
    assert not any("↳" in line for line in lines[start : start + 1])


def test_starter_role_files_carry_data_and_side_rules():
    """The role file is the append-system-prompt contract, so the latest contract lands there too."""
    orch = agents.default_content("orchestrator")
    assert "rh data check" in orch and "rh side add" in orch
    assert "Graphiker" in orch and "never an overwrite" in orch
    assert "rh data add" in agents.default_content("researcher")
    assert "rh data check" in agents.default_content("reviewer")
    assert "script and datasheet" in agents.default_content("critique")
    assert "rh data check" in agents.default_content("writer")
    # each file still names its own launch contract, not a hardcoded command
    for role in agents.STARTER_ROLES:
        assert f"agents.commands.{role}" in agents.default_content(role), role


def _result_fixture(root: Path) -> None:
    (root / "results").mkdir(exist_ok=True)
    (root / "src").mkdir(exist_ok=True)
    (root / "data.csv").write_text("x,y\n1,2\n")
    (root / "src" / "make.py").write_text("print(1)\n")
    (root / "results" / "S01.csv").write_text("x,y\n0.4,0.5\n")


def test_data_add_links_script_and_datasheet(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    _result_fixture(tmp_path)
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
                "data.csv",
                "--note",
                "first run",
                "--json",
            ]
        )
        == 0
    )
    entry = payload(capsys.readouterr().out, "{")
    assert entry["result"] == "results/S01.csv"
    assert entry["script"] == "src/make.py"
    assert entry["sources"] == ["data.csv"]
    assert entry["state"] == "current" and entry["sha256"]
    assert run(["--root", root, "data", "check", "--json"]) == 0
    report = payload(capsys.readouterr().out, "{")
    assert report["ok"] is True and report["unregistered"] == []
    # a script that does not exist is refused, not recorded
    assert (
        run(
            [
                "--root",
                root,
                "data",
                "add",
                "results/S01.csv",
                "--script",
                "src/nope.py",
            ]
        )
        == 1
    )


def test_data_check_fails_on_an_unregistered_or_changed_result(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    _result_fixture(tmp_path)
    run(["--root", root, "data", "add", "results/S01.csv", "--script", "src/make.py"])
    (tmp_path / "results" / "S02.csv").write_text("x,y\n1,2\n")
    capsys.readouterr()
    # unregistered-only is the advisory severity: exit 2, not a broken link
    assert run(["--root", root, "data", "check", "--json"]) == 2
    report = payload(capsys.readouterr().out, "{")
    assert report["unregistered"] == ["results/S02.csv"]
    assert report["blocking"] is False and report["exit_code"] == 2
    # the registered bytes changed under their record: a new run needs --replaces
    (tmp_path / "results" / "S01.csv").write_text("x,y\n0.4,0.9\n")
    assert run(["--root", root, "data", "check", "--json"]) == 1
    report = payload(capsys.readouterr().out, "{")
    assert any("changed since it was registered" in p for p in report["problems"])


def test_data_replaces_archives_and_supersedes_with_a_reason(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    _result_fixture(tmp_path)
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
            "data.csv",
        ]
    )
    (tmp_path / "results" / "S02.csv").write_text("x,y\n0.4,0.6\n")
    capsys.readouterr()
    args = [
        "--root",
        root,
        "data",
        "add",
        "results/S02.csv",
        "--script",
        "src/make.py",
        "--replaces",
        "results/S01.csv",
    ]
    # a replacement without a reason is refused: the record must explain itself
    assert run([*args, "--reason", " "]) == 1
    assert (tmp_path / "results" / "S01.csv").exists()
    assert run([*args, "--reason", "run 1 under-converged"]) == 0
    assert not (tmp_path / "results" / "S01.csv").exists()  # stale run is gone
    assert list((tmp_path / ".rh" / ".bak").glob("*/S01.csv"))  # but archived, not lost
    assert run(["--root", root, "data", "check", "--json"]) == 0
    report = payload(capsys.readouterr().out, "{")
    old = next(e for e in report["entries"] if e["result"] == "results/S01.csv")
    assert old["state"] == "superseded"
    assert old["superseded"]["reason"] == "run 1 under-converged"
    assert old["superseded"]["by"] == "results/S02.csv"
    # the old file cannot be registered as a new run after it was replaced
    (tmp_path / "results" / "S01.csv").write_text("x,y\n1,1\n")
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
            ]
        )
        == 1
    )


def test_side_projects_stay_out_of_the_main_board(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(["--root", root, "add", "task", "main step", "--id", "S01"])
    assert (
        run(
            [
                "--root",
                root,
                "side",
                "add",
                "conference slides",
                "--purpose",
                "10 min talk",
            ]
        )
        == 0
    )
    assert (
        run(
            [
                "--root",
                root,
                "add",
                "task",
                "make slides",
                "--id",
                "SL1",
                "--side",
                "conference-slides",
                "--subtask",
                "outline",
            ]
        )
        == 0
    )
    capsys.readouterr()
    # the main board: side task hidden, counted in one footer line
    assert run(["--root", root, "tasks", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert [t["id"] for t in data["tasks"]] == ["S01"]
    assert data["summary"]["total"] == 1
    assert run(["--root", root, "tasks"]) == 0
    out = capsys.readouterr().out
    assert "SL1" not in out
    assert "1 side-project task(s) (conference-slides)" in out
    # the side view shows it, indented subtask included
    assert run(["--root", root, "tasks", "--side", "conference-slides"]) == 0
    out = capsys.readouterr().out
    assert "SL1" in out and "↳ SL1.1" in out and "main step" not in out
    assert run(["--root", root, "side", "ls", "--json"]) == 0
    sides = payload(capsys.readouterr().out, "[")
    assert sides[0]["tasks"]["total"] == 1
    # a task cannot point at a side that does not exist
    assert (
        run(["--root", root, "add", "task", "x", "--id", "X1", "--side", "nope"]) == 1
    )
    # the side never moves the main phase gate: S01 is still the only main task
    assert run(["--root", root, "status", "--json"]) == 0
    assert payload(capsys.readouterr().out, "{")["summary"]["total"] == 1


def test_side_project_can_be_paused_and_done(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(["--root", root, "side", "add", "demo"])
    capsys.readouterr()
    assert run(["--root", root, "side", "set", "demo", "paused"]) == 0
    assert run(["--root", root, "side", "set", "demo", "done"]) == 0
    assert run(["--root", root, "side", "set", "demo", "invalid"]) == 2
    assert run(["--root", root, "side", "show", "demo", "--json"]) == 0
    assert payload(capsys.readouterr().out, "{")["state"] == "done"


def test_data_hash_pins_the_script_and_datasheets(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    _result_fixture(tmp_path)  # data.csv, src/make.py, results/S01.csv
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
            "data.csv",
        ]
    )
    capsys.readouterr()
    assert run(["--root", root, "data", "check", "--json"]) == 0
    capsys.readouterr()
    # edit the script after the number was produced: the link is now a lie
    (tmp_path / "src" / "make.py").write_text("print(2)\n")
    assert run(["--root", root, "data", "check", "--json"]) == 1
    report = payload(capsys.readouterr().out, "{")
    assert any(
        "script src/make.py changed since this result" in p for p in report["problems"]
    )
    # the phase gate carries it too
    assert run(["--root", root, "tasks", "--json"]) == 0
    gate = payload(capsys.readouterr().out, "{")["gate"]
    assert any("data provenance" in p and "script" in p for p in gate["problems"])
    # re-registering the same result pins the current script/datasheet state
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
                "data.csv",
            ]
        )
        == 0
    )
    # then a datasheet edit is caught in its own right
    (tmp_path / "data.csv").write_text("x,y\n9,9\n")
    capsys.readouterr()
    assert run(["--root", root, "data", "check", "--json"]) == 1
    report = payload(capsys.readouterr().out, "{")
    assert any("datasheet data.csv changed" in p for p in report["problems"])


def test_data_recheck_reuses_recorded_hashes(tmp_path, monkeypatch):
    """A check on unchanged files must not re-read every byte (size+mtime fast path)."""
    from rh import data as data_mod

    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    _result_fixture(tmp_path)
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
            "data.csv",
        ]
    )
    calls = []
    real_sha = data_mod._sha

    def counting(path):
        calls.append(path)
        return real_sha(path)

    monkeypatch.setattr(data_mod, "_sha", counting)
    assert data_mod.DataStore(tmp_path).check()["ok"] is True
    assert calls == []  # result, script and datasheet all reused their hashes


def test_data_drop_retires_a_wrong_result_with_its_reason(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    _result_fixture(tmp_path)
    run(["--root", root, "data", "add", "results/S01.csv", "--script", "src/make.py"])
    capsys.readouterr()
    # a drop without a reason would lose why it happened
    assert run(["--root", root, "data", "drop", "results/S01.csv"]) == 1
    assert (tmp_path / "results" / "S01.csv").exists()
    assert (
        run(
            [
                "--root",
                root,
                "data",
                "drop",
                "results/S01.csv",
                "--reason",
                "wrong integrator",
            ]
        )
        == 0
    )
    assert not (tmp_path / "results" / "S01.csv").exists()
    assert list((tmp_path / ".rh" / ".bak").glob("*/S01.csv"))
    assert run(["--root", root, "data", "check", "--json"]) == 0
    report = payload(capsys.readouterr().out, "{")
    old = report["entries"][0]
    assert old["state"] == "superseded"
    assert old["superseded"]["reason"] == "wrong integrator"
    assert old["superseded"]["by"] == ""
    # a dropped path is retired, never silently re-registered
    (tmp_path / "results" / "S01.csv").write_text("x,y\n1,1\n")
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
            ]
        )
        == 1
    )


def test_verify_refuses_an_unregistered_or_superseded_result(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / "results" / "S01.csv").write_text("gain\n0.42\n")
    _manuscript(
        tmp_path, "## Results\n\nThe gain was 0.42.\nevidence: results/S01.csv\n"
    )
    capsys.readouterr()
    assert run(["--root", root, "verify", "--json"]) == 1
    types = [f["type"] for f in payload(capsys.readouterr().out, "{")["findings"]]
    assert "unregistered-result" in types
    # registering it is not enough if the script moved after the result was made
    _register_result(tmp_path)
    (tmp_path / "src" / "make_fixture.py").write_text("print('fixed')\n")
    capsys.readouterr()
    assert run(["--root", root, "verify", "--json"]) == 1
    assert "stale-result" in [
        f["type"] for f in payload(capsys.readouterr().out, "{")["findings"]
    ]
    # re-pin the current script, then retire the result while a copy is still on disk
    run(
        [
            "--root",
            root,
            "data",
            "add",
            "results/S01.csv",
            "--script",
            "src/make_fixture.py",
        ]
    )
    (tmp_path / "results" / "S02.csv").write_text("gain\n0.42\n")
    run(
        [
            "--root",
            root,
            "data",
            "add",
            "results/S02.csv",
            "--script",
            "src/make_fixture.py",
            "--replaces",
            "results/S01.csv",
            "--reason",
            "integration fixed",
        ]
    )
    (tmp_path / "results" / "S01.csv").write_text("gain\n0.42\n")  # a stray copy
    capsys.readouterr()
    assert run(["--root", root, "verify", "--json"]) == 1
    finding = next(
        f
        for f in payload(capsys.readouterr().out, "{")["findings"]
        if f["type"] == "superseded-result"
    )
    assert "integration fixed" in finding["message"]


def test_parallel_writes_are_serialized(tmp_path):
    """Parallel panes share the board: a lost update is a lost experiment."""
    from concurrent.futures import ThreadPoolExecutor

    root = tmp_path
    run(["--root", str(root), "init", "--non-interactive"])
    store = tasks.TaskStore(root)

    def add(i):
        store.add(f"task {i}", task_id=f"T{i}")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(add, range(32)))
    assert len(tasks.TaskStore(root).list()) == 32


def test_role_contract_marker_and_doctor_warning(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    assert agents.CONTRACT_MARK in agents.default_content("researcher")
    assert agents.CONTRACT_MARK in (agents.read_role(tmp_path, "researcher") or "")
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.shell=sh",
            "agents.commands.researcher=sh --model {model} --system-prompt-file {agent_file} --prompt-file {prompt_file}",
        ]
    )
    capsys.readouterr()
    assert run(["--root", root, "doctor", "--json"]) == 0
    checks = {c["id"]: c for c in payload(capsys.readouterr().out, "{")["checks"]}
    assert checks["role-contract"]["warn"] is False
    # a tailored file from an older rh keeps running, but doctor says it is stale
    role = tmp_path / ".rh" / "agents" / "researcher.md"
    role.write_text(
        role.read_text().replace(agents.CONTRACT_MARK, "contract: rh 0.0.1")
    )
    assert run(["--root", root, "doctor", "--json"]) == 0
    checks = {c["id"]: c for c in payload(capsys.readouterr().out, "{")["checks"]}
    assert checks["role-contract"]["warn"] is True
    assert "researcher" in checks["role-contract"]["detail"]


def test_status_and_side_list_show_side_progress(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    run(["--root", root, "side", "add", "talk deck"])
    run(
        ["--root", root, "add", "task", "outline", "--id", "SL1", "--side", "talk-deck"]
    )
    capsys.readouterr()
    assert run(["--root", root, "status", "--json"]) == 0
    status = payload(capsys.readouterr().out, "{")
    assert status["sides"][0]["key"] == "talk-deck"
    assert status["sides"][0]["tasks"]["total"] == 1
    assert run(["--root", root, "status"]) == 0
    assert "side projects: talk-deck 0/1 active" in capsys.readouterr().out
    # a done side with work still open is flagged, not silently closed
    run(["--root", root, "side", "set", "talk-deck", "done"])
    run(["--root", root, "tasks", "set", "SL1", "working"])
    capsys.readouterr()
    assert run(["--root", root, "side"]) == 0
    assert "⚠ open tasks" in capsys.readouterr().out


def test_data_pins_upgrade_an_old_record(tmp_path, capsys):
    """An entry from pre-hash rh is not silently trusted: it says how to pin it."""
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    _result_fixture(tmp_path)
    run(["--root", root, "data", "add", "results/S01.csv", "--script", "src/make.py"])
    registry = tmp_path / ".rh" / "data.json"
    data = json.loads(registry.read_text())
    data["entries"][0].pop("script_sha256")
    registry.write_text(json.dumps(data))
    capsys.readouterr()
    assert run(["--root", root, "data", "check", "--json"]) == 1
    problems = payload(capsys.readouterr().out, "{")["problems"]
    assert any("script hash not pinned" in p and "rh data add" in p for p in problems)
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
            ]
        )
        == 0
    )
    assert run(["--root", root, "data", "check", "--json"]) == 0


def test_manuscript_format_is_config_and_resolves_the_source(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    assert run(["--root", root, "env", "set", "project.manuscript=typst"]) == 0
    capsys.readouterr()
    assert run(["--root", root, "env", "show", "--json"]) == 0
    assert payload(capsys.readouterr().out, "{")["project"]["manuscript"] == "typst"
    # `rh info` describes one contract, whichever source the format names
    assert run(["--root", root, "info", "MANUSCRIPT.typ", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["file"] == "DELIVERABLE"
    assert data["path"].endswith("MANUSCRIPT.typ")
    env = config.deep_merge(config.DEFAULT_ENV, {"project": {"manuscript": "docx"}})
    assert any("project.manuscript" in p for p in config.validate(env))


def test_verify_reads_a_typst_source(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / "results" / "S01.csv").write_text("gain\n0.42\n")
    _register_result(tmp_path)
    run(["--root", root, "env", "set", "project.manuscript=typst"])
    source = tmp_path / ".rh" / "MANUSCRIPT.typ"
    source.write_text(
        '#set page(paper: "a4", margin: 2.5cm)\n'
        "#set text(size: 11pt)\n\n"
        "= Results\n\n"
        "The gain was 0.42. // evidence: results/S01.csv\n\n"
        '#figure(image("fig.svg"), caption: [Gain 0.42 at 12 mW from run 7])\n'
    )
    capsys.readouterr()
    assert run(["--root", root, "verify", "--strict", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["format"] == "typst" and data["claims"] == 1
    # preamble numbers and the figure block are setup, not claims
    source.write_text(source.read_text().replace("0.42. //", "0.99. //"))
    capsys.readouterr()
    assert run(["--root", root, "verify", "--json"]) == 1
    findings = payload(capsys.readouterr().out, "{")["findings"]
    assert any(f["type"] == "unmatched-number" for f in findings)


def test_verify_reads_a_latex_source(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / "results" / "S01.csv").write_text("gain\n0.42\n")
    _register_result(tmp_path)
    run(["--root", root, "env", "set", "project.manuscript=latex"])
    source = tmp_path / "MANUSCRIPT.tex"
    source.write_text(
        "\\documentclass[11pt]{article}\n"
        "\\usepackage{graphicx}\n"
        "\\begin{document}\n"
        "\\section{Results}\n\n"
        "The gain was 0.42.\n"
        "% evidence: results/S01.csv\n"
        "\n"
        "\\end{document}\n"
    )
    capsys.readouterr()
    assert run(["--root", root, "verify", "--strict", "--json"]) == 0
    data = payload(capsys.readouterr().out, "{")
    assert data["format"] == "latex" and data["claims"] == 1
    source.write_text(source.read_text().replace("0.42.", "0.99."))
    capsys.readouterr()
    assert run(["--root", root, "verify", "--json"]) == 1
    assert "unmatched-number" in [
        f["type"] for f in payload(capsys.readouterr().out, "{")["findings"]
    ]


def test_verify_falls_back_to_an_existing_markdown_source(tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    (tmp_path / "results" / "S01.csv").write_text("gain\n0.42\n")
    _register_result(tmp_path)
    run(["--root", root, "env", "set", "project.manuscript=typst"])
    _manuscript(
        tmp_path, "## Results\n\nThe gain was 0.42.\nevidence: results/S01.csv\n"
    )
    capsys.readouterr()
    assert run(["--root", root, "verify", "--strict", "--json"]) == 0
    assert payload(capsys.readouterr().out, "{")["format"] == "markdown"
