"""Figure-proof discipline adopted from Iris, plus skill metadata contracts."""

import re
from pathlib import Path

from rh import agents

SKILL = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "rh"
    / "skills"
    / "research-helper"
    / "SKILL.md"
)


def test_graphiker_carries_figure_evidence_and_proof_rules():
    text = agents.default_content("graphiker")
    for needle in (
        "independent unit",
        "denominators",
        "missing pairs",
        "never invent measurements",
        "grayscale",
        "89 mm or 178 mm",
        "primary image evidence",
        "alt text",
        "ordinary record",
        "isolated copy",
        "reverse the\n  answer",
        "permuting rows",
        "human reading study",
        "rh data add",
    ):
        assert needle in text, needle


def test_skill_states_figure_evidence_and_proof_rules():
    text = SKILL.read_text(encoding="utf-8")
    for needle in (
        "independent unit with denominators",
        "alt text states the finding",
        "check grayscale",
        "89 or 178 mm",
        "row permutation",
        "synthetic outputs out of the deliverable",
    ):
        assert needle in text, needle


def test_bundled_skill_metadata_contract():
    """Front matter and length limits the skill loader expects (cf. Iris)."""
    text = SKILL.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    _, raw, body = text.split("---", 2)
    fields = dict(
        line.split(":", 1) for line in raw.strip().splitlines() if ":" in line
    )
    name = fields["name"].strip()
    description = fields["description"].strip().strip('"')
    assert name == "research-helper"
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name) and len(name) <= 64
    assert 0 < len(description) <= 1024 and not re.search(r"[<>]", description)
    assert body.strip().startswith("# ")
    assert len(body.splitlines()) < 500
    for link in re.findall(r"\]\(([^)]+)\)", body):
        assert not link.startswith(("./", "../")), link
