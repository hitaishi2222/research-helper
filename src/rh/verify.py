"""`rh verify` — pair every deliverable claim with the files that carry it.

Rule 7 says no number exists without the file that produced it. Past a few dozen
numbers nobody checks by hand, so each claim block carries its own evidence line
(`evidence: results/S07.csv, LITERATURE.md`) and this module checks the claim
against exactly those files — never against the whole project.

The write-up may be Markdown, Typst or LaTeX (`project.manuscript`), and its file
follows `project.deliverable` (MANUSCRIPT.*, REPORT.*, SLIDES.md, NOTES.md,
LETTER.*, or the configured other file): in a typeset
source the evidence line is a comment (`// evidence: …` / `% evidence: …`), the
preamble is setup rather than a claim, and figure/table environments are skipped.

What it can prove: the cited file exists (and, for a result, is registered,
current and unchanged), and every number in the claim appears in it. What it
cannot prove: that the number was copied into the right sentence, or that a
coincidental match elsewhere in the cited file is the intended one.

A clean run records the digest of the bytes it checked (`.rh/verify.json`), so a
pass is a statement about a document, not a mood: editing the source afterwards
makes that pass stale, and `rh status` / `rh tasks` say so until it is re-run.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from . import config, data as data_mod, paths

NUMBER = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
# The evidence line is prose in Markdown and a comment in the typeset sources:
# `// evidence: ...` (Typst) or `% evidence: ...` (LaTeX).
EVIDENCE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:(?://|%)\s*)?\**evidence\**\s*:\s*(.+)$", re.IGNORECASE
)
# A typeset source may end the claim line with its comment: `0.42 // evidence: …`.
EVIDENCE_INLINE = re.compile(r"(?://|%)\s*\**evidence\**\s*:\s*(.+)$", re.IGNORECASE)
BRACKETED = re.compile(r"\[[^\]]*\]")
MAX_READ = 5_000_000  # shortcut: a bigger results file is read truncated, upgrade if that bites
STAMP = "verify.json"

EXT = {"markdown": ".md", "typst": ".typ", "latex": ".tex"}
TYPST_HEADING = re.compile(r"^=+\s")
LATEX_HEADING = re.compile(
    r"^\\(?:part|chapter|section|subsection|subsubsection|paragraph|title|author|"
    r"date|maketitle)\b"
)
# Structural blocks are not claims: preamble directives, figures, tables, includes.
TYPST_DIRECTIVE = re.compile(r"^\s*#(?:set|show|import|include|let|define)\b")
STRUCTURAL = {
    "typst": re.compile(r"^(?:#(?:figure|image|table|align|grid|outline|bibliography)\b)"),
    "latex": re.compile(
        r"^(?:\\(?:begin|end|includegraphics|caption|label|usepackage|documentclass|"
        r"newcommand|setlength|geometry|centering|toprule|midrule|bottomrule|hline|"
        r"bibliography|bibliographystyle|printbibliography)\b)"
    ),
}


def stamp_path(root: Path) -> Path:
    return paths.rh_dir(root) / STAMP


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def record(root: Path) -> dict | None:
    """The recorded clean pass, or None. A corrupt record is treated as absent."""
    try:
        data = json.loads(stamp_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("sha256") else None


def write_stamp(root: Path, result: dict) -> dict:
    """Record that the current bytes passed — the gate's only evidence of a pass."""
    from .tasks import now_iso

    record = {
        "file": result["file"],
        "sha256": result["sha256"],
        "claims": result["claims"],
        "when": now_iso(),
    }
    path = stamp_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return record


def stale(root: Path, path: Path) -> dict | None:
    """The recorded pass when it no longer describes this file's bytes."""
    record_ = record(root)
    if record_ is None or not path.is_file():
        return None
    return None if record_["sha256"] == digest(path) else record_


def candidate(root: Path, env: dict | None = None) -> tuple[Path, str]:
    """The source the configured deliverable+format names, whether or not it exists yet."""
    env = env if env is not None else config.load_env(root)
    name = config.deliverable_filename(env)
    fmt = config.deliverable_format_for(env, name) if name else "markdown"
    if not name:  # deliverable=other without a file: fall back to the manuscript name
        name = "MANUSCRIPT.md"
    in_rh = paths.rh_dir(root) / name
    at_root = root / name
    for path in (in_rh, at_root):
        if path.is_file():
            return path, fmt
    return (in_rh if paths.rh_dir(root).is_dir() else at_root), fmt


def source(root: Path, env: dict | None = None) -> tuple[Path, str]:
    """The deliverable source and its grammar: the configured file first, then its stem-mates.

    `other` names one exact file, so there is nothing to fall back to; the stemmed
    kinds keep the old behavior of finding MANUSCRIPT.typ when markdown is configured.
    """
    configured, fmt = candidate(root, env)
    if configured.is_file():
        return configured, fmt
    env = env if env is not None else config.load_env(root)
    if config.deliverable_kind(env) == "other":
        return configured, fmt
    stem = configured.stem
    for name in ("markdown", "typst", "latex"):
        if name == fmt:
            continue
        for base in (paths.rh_dir(root), root):
            path = base / f"{stem}{EXT[name]}"
            if path.is_file():
                return path, name
    return configured, fmt


def manuscript(root: Path, env: dict | None = None) -> tuple[Path, str]:
    """Backwards-compatible alias for `source` (the deliverable, whatever its kind)."""
    return source(root, env)


def _body(text: str, grammar: str) -> str:
    """Blank out setup (not prose) while keeping line numbers faithful to the source.

    LaTeX: only the document body counts. Typst: `#set`/`#show`/`#import`/`#let`
    lines are setup, not claims.
    """
    if grammar not in ("latex", "typst"):
        return text
    keep: list[str] = []
    inside = False
    for line in text.splitlines():
        if grammar == "latex":
            if "\\begin{document}" in line:
                inside = True
                keep.append("")
                continue
            if "\\end{document}" in line:
                inside = False
                keep.append("")
                continue
            keep.append(line if inside else "")
        else:
            keep.append("" if TYPST_DIRECTIVE.match(line) else line)
    return "\n".join(keep)


def blocks(text: str) -> list[tuple[int, list[str]]]:
    """Blank-line separated blocks outside fenced code, with their 1-based line."""
    out: list[tuple[int, list[str]]] = []
    current: list[str] = []
    start = 0
    fenced = False
    for i, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        if not line.strip():
            if current:
                out.append((start, current))
                current = []
            continue
        if not current:
            start = i
        current.append(line)
    if current:
        out.append((start, current))
    return out


def _cites(value: str) -> list[str]:
    return [c.strip().strip("`") for c in re.split(r"[,\s]+", value) if c.strip()]


def _segments(start: int, lines: list[str]):
    """Split one block at its `evidence:` lines: (line_no, claim_lines, cites).

    A claim block ends with its evidence line, so the text before it is the claim
    and anything after starts the next one. A block that is only an evidence line
    yields no claim lines, which the caller attaches to the previous claim.
    """
    pending: list[str] = []
    pending_start = start
    for offset, line in enumerate(lines):
        match = EVIDENCE.match(line.strip())
        if match is None:
            inline = EVIDENCE_INLINE.search(line)
            if inline is not None:
                before = line[: inline.start()].rstrip()
                if before:
                    if not pending:
                        pending_start = start + offset
                    pending.append(before)
                yield pending_start, pending, _cites(inline.group(1))
                pending = []
                pending_start = start + offset + 1
                continue
        if match:
            yield pending_start, pending, _cites(match.group(1))
            pending = []
            pending_start = start + offset + 1
            continue
        if not pending:
            pending_start = start + offset
        pending.append(line)
    if pending:
        yield pending_start, pending, []


def _is_heading(lines: list[str], grammar: str = "markdown") -> bool:
    for line in lines:
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        if grammar == "typst" and TYPST_HEADING.match(text):
            continue
        if grammar == "latex" and LATEX_HEADING.match(text):
            continue
        return False
    return True


def _structural(lines: list[str], grammar: str) -> bool:
    """A figure/table/preamble block is not a prose claim."""
    pattern = STRUCTURAL.get(grammar)
    for line in lines:
        text = line.strip()
        if not text:
            continue
        return bool(pattern and pattern.match(text))
    return False


def numbers(text: str) -> list[str]:
    """Numeric tokens in a claim, minus citation brackets and bare years."""
    cleaned = BRACKETED.sub(" ", text)
    out: list[str] = []
    for match in NUMBER.finditer(cleaned):
        token = match.group(0)
        if re.fullmatch(r"\d{4}", token) and 1900 <= int(token) <= 2100:
            continue  # a year is a citation, not a measurement
        out.append(token)
    return out


def _values(path: Path) -> set[float] | None:
    """Every number in a cited file, by value; None when it cannot be read."""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            text = fh.read(MAX_READ)
    except OSError:
        return None
    return {float(t) for t in NUMBER.findall(text)}


def _result_key(root: Path, path: Path) -> str | None:
    """Key for a cited file under `results/`, else None (other evidence is free form)."""
    try:
        resolved = path.resolve()
        resolved.relative_to((root / "results").resolve())
        return resolved.relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def check(root: Path) -> dict:
    manuscript_path, grammar = manuscript(root)
    if not manuscript_path.is_file():
        return {
            "root": str(root),
            "file": str(manuscript_path),
            "format": grammar,
            "claims": 0,
            "sha256": "",
            "stamp": None,
            "findings": [],
            "ok": True,
            "message": f"no deliverable source yet ({manuscript_path.name}) — nothing to verify",
        }
    text = manuscript_path.read_text(encoding="utf-8", errors="replace")
    text = _body(text, grammar)
    claims: list[dict] = []
    for start, lines in blocks(text):
        for line_no, claim_lines, cites in _segments(start, lines):
            if not claim_lines:
                # a bare `evidence:` block belongs to the claim above it
                if cites and claims:
                    claims[-1]["cites"].extend(cites)
                continue
            if _is_heading(claim_lines, grammar) or _structural(claim_lines, grammar):
                continue
            claims.append(
                {"line": line_no, "text": "\n".join(claim_lines), "cites": list(cites)}
            )

    store = data_mod.DataStore(root)
    registry = store.load()
    by_result = {str(e.get("result")): e for e in registry["entries"]}
    current = {
        str(e.get("result"))
        for e in registry["entries"]
        if e.get("state", "current") == "current"
    }
    retired = {
        str(e.get("result")): e
        for e in registry["entries"]
        if e.get("state") == "superseded"
    }
    # only cited results are hashed: a registered result whose script/datasheet
    # moved is no longer evidence
    freshness: dict[str, bool] = {}

    findings: list[dict] = []
    cache: dict[str, set[float] | None] = {}
    for claim in claims:
        if not claim["cites"]:
            findings.append(
                {
                    "type": "no-evidence",
                    "line": claim["line"],
                    "message": "claim has no `evidence:` line",
                    "rule": 7,
                }
            )
            continue
        found: set[float] = set()
        missing_any = False
        for cite in claim["cites"]:
            path = Path(cite)
            path = path if path.is_absolute() else root / path
            if path.is_absolute() and manuscript_path.resolve() == path.resolve():
                continue  # never cite the manuscript itself
            if cite not in cache:
                cache[cite] = _values(path) if path.is_file() else None
            if cache[cite] is None:
                missing_any = True
                findings.append(
                    {
                        "type": "missing-file",
                        "line": claim["line"],
                        "path": cite,
                        "message": f"cited file {cite} does not exist",
                        "rule": 7,
                    }
                )
                continue
            key = _result_key(root, path)
            if key is not None and key in current and key not in freshness:
                freshness[key] = not store.entry_problems(by_result[key])
            if key is not None and key in current and not freshness[key]:
                findings.append(
                    {
                        "type": "stale-result",
                        "line": claim["line"],
                        "path": cite,
                        "message": f"cited result {cite} no longer matches its script or "
                        "datasheet — run `rh data check` and re-register the new run",
                        "rule": 7,
                    }
                )
            if key is not None and key not in current:
                # existing and current are different things: a citation is only
                # provenance when the file is registered and not retired.
                old = retired.get(key)
                findings.append(
                    {
                        "type": "superseded-result" if old else "unregistered-result",
                        "line": claim["line"],
                        "path": cite,
                        "message": (
                            f"cited result {cite} was superseded "
                            f"({(old or {}).get('superseded', {}).get('reason') or 'no reason'})"
                            if old
                            else f"cited result {cite} is not registered — "
                            f"`rh data add {cite} --script <file>`"
                        ),
                        "rule": 7,
                    }
                )
            found |= cache[cite]
        if missing_any:
            continue  # one actionable finding beats one per number
        for token in numbers(claim["text"]):
            if float(token) not in found:
                findings.append(
                    {
                        "type": "unmatched-number",
                        "line": claim["line"],
                        "number": token,
                        "cites": list(claim["cites"]),
                        "message": f"{token} appears in none of {', '.join(claim['cites'])}",
                        "rule": 7,
                    }
                )

    hard = [f for f in findings if f["type"] != "no-evidence"]
    sha = digest(manuscript_path)
    record_ = record(root)
    return {
        "root": str(root),
        "file": str(manuscript_path),
        "format": grammar,
        "claims": len(claims),
        "sha256": sha,
        "stamp": {**record_, "current": record_["sha256"] == sha} if record_ else None,
        "findings": findings,
        "ok": not hard,
        "message": "",
    }
