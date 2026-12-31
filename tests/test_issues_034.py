"""The 2026-12-31 issue batch: resume naming, agent send, search context, taste UI, live terminal."""

import json
import shutil
from pathlib import Path

import pytest

from rh import agentstate, cli, config, kweb, knowledge, notify, search, spawn


def run(argv):
    return cli.main(argv)


def payload(out, opener="{"):
    return json.loads(out[out.index(opener) :])


def test_resume_prompt_names_finished_unclosed_agents(tmp_path, capsys):
    root = str(tmp_path)
    assert run(["--root", root, "init", "--non-interactive"]) == 0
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
    reports = tmp_path / ".rh" / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    for name, outcome in (
        ("done-agent", "ok"),
        ("blocked-agent", "blocked"),
        ("failed-agent", "failed"),
        ("closed-agent", "closed"),
    ):
        agentstate.write_open(tmp_path, name=name, role="researcher")
        if outcome != "closed":
            (reports / f"{name}.md").write_text("report\n")
        agentstate.mark_done(tmp_path, name, outcome=outcome)
    agentstate.write_open(tmp_path, name="open-agent", role="researcher")
    capsys.readouterr()
    assert run(["--root", root, "resume", "--dry-run", "--json"]) == 0
    prompt = payload(capsys.readouterr().out)["prompt"]
    for name in ("done-agent", "blocked-agent", "failed-agent"):
        assert name in prompt
        assert f".rh/reports/{name}.md" in prompt
    assert "open-agent" not in prompt
    assert "closed-agent" not in prompt
    assert "report\n" not in prompt


def test_agent_send_uses_agents_send_and_keeps_state_on_failure(tmp_path, capsys):
    root = str(tmp_path)
    assert run(["--root", root, "init", "--non-interactive"]) == 0
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.commands.researcher=pi --model {model} {prompt}",
            "agents.spawn=true {command}",
            "agents.send=printf '%s|%s' {name} {message} > {root}/sent.txt",
        ]
    )
    agentstate.write_open(tmp_path, name="rh-demo-RES-1", role="researcher")
    state = tmp_path / ".rh" / "agents" / "rh-demo-RES-1.json"
    before = state.read_bytes()
    capsys.readouterr()
    assert (
        run(
            [
                "--root",
                root,
                "agent",
                "send",
                "rh-demo-RES-1",
                "focus on S07 first",
                "--json",
            ]
        )
        == 0
    )
    data = payload(capsys.readouterr().out)
    assert data["sent"] is True and data["via"] == "agents.send"
    assert (tmp_path / "sent.txt").read_text() == ("rh-demo-RES-1|focus on S07 first")
    assert state.read_bytes() == before

    run(["--root", root, "env", "set", "agents.send=exit 7"])
    capsys.readouterr()
    assert run(["--root", root, "agent", "send", "rh-demo-RES-1", "try", "--json"]) == 1
    failed = payload(capsys.readouterr().out)
    assert failed["sent"] is False
    assert state.read_bytes() == before


def test_agent_send_blank_template_refuses_and_prints_placeholders(tmp_path, capsys):
    root = str(tmp_path)
    assert run(["--root", root, "init", "--non-interactive"]) == 0
    agentstate.write_open(tmp_path, name="RES-1", role="researcher")
    capsys.readouterr()
    assert run(["--root", root, "agent", "send", "RES-1", "hello"]) == 1
    err = capsys.readouterr().err
    assert "agents.send" in err and "{name}" in err and "{message}" in err
    assert "tmux send-keys" not in err


def test_agent_send_templates_come_from_harnesses_json():
    for backend in ("tmux", "tuios", "herdr"):
        tmpl = config.load_backends()[backend]["send"]
        assert "{name}" in tmpl and "{message}" in tmpl, backend
    env = config.deep_merge(config.DEFAULT_ENV, {"agents": {"backend": "tmux"}})
    template, source = notify.resolve_send_template(env, "tmux")
    assert source == "backends.tmux.send" and "{name}" in template
    env["agents"]["send"] = "my-send {name} {message}"
    template, source = notify.resolve_send_template(env, "tmux")
    assert source == "agents.send" and template == "my-send {name} {message}"


def test_search_hits_carry_the_nearest_heading_in_both_engines(tmp_path, capsys):
    rh = tmp_path / ".rh"
    rh.mkdir()
    (rh / "LITERATURE.md").write_text(
        "# Paper One\n\nintro\n\n## Methods\n\ngain = 0.42\n\n"
        "## Results\n\nanother gain = 0.43\n"
    )
    py_hits = search.search_python(tmp_path, "gain")
    assert [h.context for h in py_hits] == [
        ["## Methods"],
        ["## Results"],
    ]
    if shutil.which("rg"):
        rg_hits = search.search_rg(tmp_path, "gain", smart_case=False)
        assert [h.context for h in rg_hits] == [h.context for h in py_hits]
    else:
        pytest.skip("rg is not installed on this runner")
    assert py_hits[0].render(tmp_path).splitlines()[1].strip() == "## Methods"

    (tmp_path / ".rh" / "env.json").write_text("{}\n")
    capsys.readouterr()
    assert run(["--root", str(tmp_path), "search", "gain", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows[0]["context"] == ["## Methods"]
    assert run(["--root", str(tmp_path), "search", "gain"]) == 0
    assert "    ## Methods" in capsys.readouterr().out


def test_web_ui_lists_edits_and_deletes_tastes(tmp_path):
    store = knowledge.KnowledgeStore(tmp_path / "knowledge.db")
    entry = store.add_taste("python", "Prefer pathlib over os.path")["entry"]
    status, data = kweb.handle(store, "GET", "/api/tastes?topic=python", {})
    assert status == 200 and [t["id"] for t in data["tastes"]] == [entry["id"]]
    status, edited = kweb.handle(
        store,
        "PUT",
        f"/api/tastes/{entry['id']}",
        {"rule": "Prefer pathlib", "why": "cleaner paths", "tags": ["style"]},
    )
    assert status == 200
    assert edited["entry"]["rule"] == "Prefer pathlib"
    assert edited["entry"]["why"] == "cleaner paths"
    assert edited["entry"]["tags"] == ["style"]
    assert kweb.handle(store, "PUT", f"/api/tastes/{entry['id']}", {})[0] == 400
    assert kweb.handle(store, "PUT", "/api/tastes/999", {"rule": "x"})[0] == 404
    status, deleted = kweb.handle(store, "DELETE", f"/api/tastes/{entry['id']}", {})
    assert status == 200 and deleted["id"] == entry["id"]
    assert store.list_tastes() == []
    for needle in ("/api/tastes", "tastes", 'id="f-rule"'):
        assert needle in kweb.INDEX, needle


def test_terminal_plan_keeps_the_shell_usable():
    env = config.deep_merge(config.DEFAULT_ENV, {})
    plan = spawn.terminal_plan(Path("/tmp"), env, "echo hi", split="vertical")
    assert plan["argv"][1] == "-c"
    script = plan["argv"][2]
    assert script.startswith("echo hi\n")
    assert script.rstrip().endswith(f"exec {plan['shell']}")
