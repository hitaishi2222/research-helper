"""`rh learn` (global knowledge DB) and `project.deliverable` (phase 8 kind)."""

import json

import pytest

from rh import artifacts, cli, config, knowledge, tasks


def run(argv):
    return cli.main(argv)


def payload(out, opener="{"):
    return json.loads(out[out.index(opener) :])


@pytest.fixture
def store(tmp_path, monkeypatch):
    db = tmp_path / "knowledge.db"
    monkeypatch.setenv("RH_LEARN_DB", str(db))
    return knowledge.KnowledgeStore(db)


# -- knowledge store ---------------------------------------------------------


def test_entries_topics_search_and_links(store):
    learning = store.add_entry(
        "learning",
        "Photonics Lab",
        "Calibrate first",
        "Dark frame before sweeps",
        tags=["Laser, optics"],
    )["entry"]
    assert learning["topic"] == "photonics-lab"
    assert learning["tags"] == ["laser", "optics"]

    mistake = store.add_entry(
        "mistake",
        "photonics-lab",
        "Swept blind",
        "Counts drifted",
        fix="Dark frame first",
        link_id=learning["id"],
    )["entry"]
    shown = store.show("learning", learning["id"])
    assert [m["id"] for m in shown["links"]["mistakes"]] == [mistake["id"]]
    shown = store.show("mistake", mistake["id"])
    assert [l["id"] for l in shown["links"]["learnings"]] == [learning["id"]]

    topics = store.topics()
    assert topics == [
        {
            "topic": "photonics-lab",
            "mistakes": 1,
            "learnings": 1,
            "instructions": 0,
            "map": 0,
            "open_map": 0,
        }
    ]
    hits = store.search("dark frame")
    assert {h["kind"] for h in hits} == {"mistake", "learning"}
    assert store.search("dark", kind="instruction") == []


def test_duplicate_warns_but_writes(store):
    first = store.add_entry("learning", "optics", "Calibrate first", "one")["entry"]
    again = store.add_entry("LEARNING".lower(), "optics", "calibrate  FIRST", "two")
    assert again["duplicate"] == {
        "kind": "learning",
        "id": first["id"],
        "title": "Calibrate first",
    }
    assert len(store.list_entries("learning")) == 2


def test_edit_corrects_and_retire_supersedes(store):
    entry = store.add_entry("mistake", "optics", "Wrong title", "detail", fix="x")[
        "entry"
    ]
    edited = store.edit("mistake", entry["id"], title="Right title", fix="y")["entry"]
    assert edited["title"] == "Right title" and edited["fix"] == "y"

    other = store.add_entry("mistake", "optics", "Replacement", "d")["entry"]
    retired = store.retire(
        "mistake", entry["id"], "recorded wrong", superseded_by=f"mistake:{other['id']}"
    )
    assert (
        retired["state"] == "retired"
        and retired["superseded_by"] == f"mistake:{other['id']}"
    )
    assert store.search("Right title") == []  # retired rows never surface
    assert [e["id"] for e in store.list_entries("mistake", include_retired=True)] == [
        entry["id"],
        other["id"],
    ]
    with pytest.raises(ValueError):
        store.retire("mistake", entry["id"], "again")
    with pytest.raises(ValueError):
        store.retire("mistake", other["id"], "")  # reason is mandatory


def test_long_one_liners_warn(store):
    result = store.add_entry("learning", "t", "x" * 300, "short")
    assert any("300 chars" in w for w in result["warnings"])


def test_map_open_then_filled(store):
    m = store.add_map("optics", "Gain saturates?", approach="thermal")["entry"]
    assert m["open"] is True
    assert store.list_entries("map", open_only=True)[0]["id"] == m["id"]

    store.add_step(m["id"], "log detector temperature")
    solved = store.add_variation(m["id"], "temperature stable", "blame electronics")
    assert solved["open"] is False
    assert solved["steps"] == ["log detector temperature"]
    assert solved["variations"] == [
        {"when": "temperature stable", "then": "blame electronics"}
    ]
    assert store.topics()[0]["open_map"] == 0

    edited = store.edit("map", m["id"], problem="Why does gain saturate?")["entry"]
    assert edited["problem"] == "Why does gain saturate?"


def test_cli_round_trip(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("RH_LEARN_DB", str(tmp_path / "k.db"))
    assert (
        run(
            [
                "learn",
                "add",
                "learning",
                "--topic",
                "Photonics",
                "Calibrate first",
                "-m",
                "Dark frame first",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert (
        run(
            [
                "learn",
                "add",
                "mistake",
                "--topic",
                "photonics",
                "Swept blind",
                "-m",
                "drifted",
                "--fix",
                "dark frame first",
                "--learning",
                "1",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert run(["learn", "topics", "--json"]) == 0
    topics = payload(capsys.readouterr().out, "[")
    assert topics[0]["topic"] == "photonics" and topics[0]["mistakes"] == 1

    assert run(["learn", "search", "dark", "frame", "--json"]) == 0
    hits = payload(capsys.readouterr().out, "[")
    assert {h["kind"] for h in hits} == {"mistake", "learning"}

    assert (
        run(["learn", "edit", "mistake", "1", "--title", "Swept without dark frame"])
        == 0
    )
    capsys.readouterr()
    assert run(["learn", "show", "mistake", "1", "--json"]) == 0
    shown = payload(capsys.readouterr().out)
    assert shown["entry"]["title"] == "Swept without dark frame"
    assert shown["links"]["learnings"][0]["id"] == 1


# -- deliverable -------------------------------------------------------------


def test_deliverable_defaults_to_manuscript(tmp_path):
    root = str(tmp_path)
    assert run(["--root", root, "init"]) == 0
    env = config.load_env(tmp_path)
    assert env["project"]["deliverable"] == "manuscript"
    assert config.deliverable_filename(env) == "MANUSCRIPT.md"
    assert tasks.phase_name(8) == "8 DELIVERABLE"


def test_deliverable_filenames():
    cases = {
        ("manuscript", "typst"): "MANUSCRIPT.typ",
        ("report", "latex"): "REPORT.tex",
        ("presentation", "typst"): "SLIDES.md",
        ("notes", "latex"): "NOTES.md",
        ("letter", "markdown"): "LETTER.md",
    }
    for (kind, fmt), name in cases.items():
        env = {
            "project": {"deliverable": kind, "manuscript": fmt, "deliverable_file": ""}
        }
        assert config.deliverable_filename(env) == name, (kind, fmt)


def test_other_deliverable_needs_its_file():
    base = config.deep_merge(config.DEFAULT_ENV, {})
    base["project"].update(deliverable="other", deliverable_file="")
    assert any("deliverable_file" in p for p in config.validate(base))
    base["project"]["deliverable_file"] = "PROPOSAL.md"
    assert not any("deliverable" in p for p in config.validate(base))
    assert config.deliverable_filename(base) == "PROPOSAL.md"


def test_layout_and_verify_gate_follow_the_kind():
    notes = {"project": {"deliverable": "notes"}}
    report = {"project": {"deliverable": "report"}}
    assert config.layout_expected(report) and not config.layout_expected(notes)
    assert config.verify_gated(report) and not config.verify_gated(notes)


def test_verify_follows_a_report(tmp_path, capsys):
    root = str(tmp_path)
    assert run(["--root", root, "init"]) == 0
    assert run(["--root", root, "env", "set", "project.deliverable=report"]) == 0
    (tmp_path / ".rh" / "notes.md").write_text("gain 42\n")
    (tmp_path / ".rh" / "REPORT.md").write_text(
        "# Report\n\nThe gain is 42.\n\nevidence: .rh/notes.md\n"
    )
    capsys.readouterr()
    assert run(["--root", root, "verify", "--strict", "--json"]) == 0
    data = payload(capsys.readouterr().out)
    assert data["file"].endswith("REPORT.md")


def test_notes_are_exempt_from_the_phase8_gate(tmp_path):
    root = str(tmp_path)
    assert run(["--root", root, "init"]) == 0
    assert run(["--root", root, "env", "set", "project.deliverable=notes"]) == 0
    (tmp_path / ".rh" / "NOTES.md").write_text("# Notes\n\nunchecked prose\n")
    env = config.load_env(tmp_path)
    assert config.verify_warnings(tmp_path, env) == []


def test_info_resolves_every_deliverable_source():
    for name in ("REPORT.md", "REPORT.typ", "SLIDES.md", "NOTES.md", "LETTER.tex"):
        assert artifacts.resolve(name) == "DELIVERABLE", name
