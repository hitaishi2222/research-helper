"""`rh taste` — the user's coding taste, a table in the global knowledge DB."""

import json

import pytest

from rh import cli, knowledge


def run(argv):
    return cli.main(argv)


@pytest.fixture
def store(tmp_path, monkeypatch):
    db = tmp_path / "knowledge.db"
    monkeypatch.setenv("RH_LEARN_DB", str(db))
    return knowledge.KnowledgeStore(db)


def test_taste_crud(store):
    entry = store.add_taste(
        "Python",
        "Prefer pathlib over os.path",
        why="fewer imports",
        tags=["style, typing"],
    )["entry"]
    assert entry["topic"] == "python"
    assert entry["tags"] == ["style", "typing"]
    assert [t["id"] for t in store.list_tastes(topic="python")] == [entry["id"]]
    assert store.list_tastes(topic="rust") == []

    again = store.add_taste("python", "prefer PATHLIB over os.path")
    assert again["duplicate"] == {"id": entry["id"], "rule": entry["rule"]}
    assert len(store.list_tastes()) == 2  # a duplicate warns, never blocks

    edited = store.edit_taste(entry["id"], rule="Prefer pathlib", tags=[])["entry"]
    assert edited["rule"] == "Prefer pathlib" and edited["tags"] == []

    for bad in ({"bogus": "x"}, {"rule": "   "}, {}):
        with pytest.raises(ValueError):
            store.edit_taste(entry["id"], **bad)

    assert store.delete_taste(entry["id"])["id"] == entry["id"]
    with pytest.raises(KeyError):
        store.delete_taste(entry["id"])


def test_taste_cli_round_trip(store, tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    capsys.readouterr()

    assert (
        run(
            [
                "--root",
                root,
                "taste",
                "add",
                "Prefer pathlib over os.path",
                "--topic",
                "python",
                "--why",
                "fewer imports",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert run(["--root", root, "taste", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows[0]["rule"] == "Prefer pathlib over os.path"

    assert (
        run(
            [
                "--root",
                root,
                "taste",
                "edit",
                str(rows[0]["id"]),
                "--rule",
                "Pathlib only",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert run(["--root", root, "taste", "list"]) == 0
    out = capsys.readouterr().out
    assert "Pathlib only" in out
    assert "not an instruction" in out  # the ask-first reminder rides the listing

    assert run(["--root", root, "taste", "delete", str(rows[0]["id"])]) == 0
    capsys.readouterr()
    assert run(["--root", root, "taste", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_taste_usage_errors_are_non_zero(store, tmp_path, capsys):
    root = str(tmp_path)
    run(["--root", root, "init"])
    capsys.readouterr()
    assert run(["--root", root, "taste", "add", "Be terse"]) == 1  # no --topic
    assert run(["--root", root, "taste", "delete", "99"]) == 1  # unknown id
    assert run(["--root", root, "taste", "edit", "x", "--rule", "y"]) == 2  # not an id


def test_status_names_known_taste(store, tmp_path, capsys):
    store.add_taste("python", "Prefer pathlib over os.path")
    root = str(tmp_path)
    run(["--root", root, "init"])
    capsys.readouterr()
    assert run(["--root", root, "status"]) == 0
    assert "known taste: 1" in capsys.readouterr().out
