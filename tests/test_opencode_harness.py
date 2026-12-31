"""OpenCode as a first-class harness (its CLI and desktop app share one server)."""

import json

from rh import cli, config, spawn


def run(argv):
    return cli.main(argv)


def payload(out):
    return json.loads(out[out.index("{") :])


def test_opencode_harness_template_is_data_only_and_valid():
    spec = config.load_harnesses()["opencode"]
    assert spec["cli"] == "opencode"
    assert spec["skills_discovered"] is True
    orchestrator = spec["commands"]["orchestrator"]
    default = spec["commands"]["default"]
    assert orchestrator.startswith("opencode mini ")
    assert default.startswith("opencode run ")
    for tmpl in (orchestrator, default):
        assert "{agent_file_contents}" in tmpl
        assert "{prompt}" in tmpl
        assert "{provider}/{model}" in tmpl
        assert "--skill" not in tmpl
    env = config.deep_merge(config.DEFAULT_ENV, {})
    assert config.apply_harness(env, "opencode") is True
    assert env["agents"]["cli"] == "opencode"
    assert env["agents"]["commands"]["orchestrator"] == orchestrator
    assert env["agents"]["commands"]["default"] == default
    assert config.validate(env) == []


def test_opencode_resume_dry_run_and_doctor_accept_inline_role_file(
    tmp_path, capsys, monkeypatch
):
    root = str(tmp_path)
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    run(["--root", root, "init", "--non-interactive"])
    spec = config.load_harnesses()["opencode"]
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.roles.orchestrator=opencode/deepseek-v4.1-flash-free",
            f"agents.commands.orchestrator={spec['commands']['orchestrator']}",
            "agents.shell=sh",
            "agents.split=vertical",
        ]
    )
    capsys.readouterr()

    assert run(["--root", root, "doctor", "--json"]) == 0
    checks = {c["id"]: c for c in payload(capsys.readouterr().out)["checks"]}
    assert checks["commands.orchestrator.placeholders"]["ok"] is True
    assert checks["commands.orchestrator.binary"]["ok"] is True

    assert run(["--root", root, "resume", "--dry-run", "--json"]) == 0
    plan = payload(capsys.readouterr().out)
    assert plan["argv"][:3] == ["opencode", "mini", "--model"]
    assert plan["argv"][3] == "opencode/deepseek-v4.1-flash-free"
    prompt = " ".join(plan["argv"][5:])
    assert "ORCHESTRATOR agent" in prompt
    assert "Load the `research-helper` skill" in prompt
    assert plan["notes"] == []


def test_opencode_is_never_the_default_harness(tmp_path, capsys):
    """Adding a harness template must not pick it for the user."""
    root = str(tmp_path)
    assert run(["--root", root, "init", "--non-interactive"]) == 0
    env = config.load_env(tmp_path)
    assert env["agents"]["cli"] == ""
    assert env["agents"]["commands"]["orchestrator"] == ""
    assert env["agents"]["commands"]["default"] == ""
    assert "opencode" in config.harness_names()
    # apply_harness acts only when the user explicitly names the harness
    blank = config.deep_merge(config.DEFAULT_ENV, {})
    assert config.apply_harness(blank, "") is False
    assert blank["agents"]["cli"] == ""
    chosen = config.deep_merge(config.DEFAULT_ENV, {})
    assert config.apply_harness(chosen, "opencode") is True
    assert chosen["agents"]["cli"] == "opencode"


def test_composite_provider_model_is_dropped_when_unset(tmp_path):
    template = (
        'opencode run --model {provider}/{model} "{agent_file_contents} {prompt}"'
    )
    env = config.deep_merge(
        config.DEFAULT_ENV,
        {
            "agents": {
                "commands": {"default": template},
                "roles": {"researcher": {}},
            }
        },
    )
    plan = spawn.launch_plan(
        tmp_path, env, "researcher", "Read brief", tmp_path / "brief.md"
    )
    assert plan["argv"][0] == "opencode" and plan["argv"][1] == "run"
    assert "--model" not in plan["argv"]
    assert any("{provider}/{model}" in note for note in plan["notes"])

    env["agents"]["roles"]["researcher"] = {"provider": "opencode", "model": "m"}
    plan = spawn.launch_plan(
        tmp_path, env, "researcher", "Read brief", tmp_path / "brief.md"
    )
    assert plan["argv"][:4] == ["opencode", "run", "--model", "opencode/m"]


def test_spawn_with_opencode_template_inlines_role_without_wiring_warning(
    tmp_path, capsys
):
    root = str(tmp_path)
    run(["--root", root, "init", "--non-interactive"])
    spec = config.load_harnesses()["opencode"]
    run(
        [
            "--root",
            root,
            "env",
            "set",
            "agents.roles.researcher=opencode/m",
            f"agents.commands.default={spec['commands']['default']}",
        ]
    )
    capsys.readouterr()
    assert (
        run(["--root", root, "spawn", "researcher", "do S01", "--dry-run", "--json"])
        == 0
    )
    data = payload(capsys.readouterr().out)
    argv = data["argv"]
    assert argv[:4] == ["opencode", "run", "--model", "opencode/m"]
    assert "# RESEARCHER agent" in argv[-1]
    assert "Read .rh/briefs/" in argv[-1]
    assert not any("not wired" in note for note in data["notes"])
