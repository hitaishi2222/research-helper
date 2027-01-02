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

import glob
import hashlib
import json
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from . import config, data as data_mod, paths

NUMBER = re.compile(r"(?<![\w.])[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
# Numbers embedded in identifiers (n589, ensemble_at_0.5893um, eq38) are
# evidence too; standalone ID prefixes stay excluded so S07 does not count as 7.
EMBEDDED_NUMBER = re.compile(r"(?<=[A-Za-z_])\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?![\d.])")
# The evidence line is prose in Markdown and a comment in the typeset sources:
# `// evidence: ...` (Typst) or `% evidence: ...` (LaTeX).
EVIDENCE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:(?://|%)\s*)?\**evidence\**\s*:\s*(.+)$", re.IGNORECASE
)
# A typeset source may end the claim line with its comment: `0.42 // evidence: …`.
EVIDENCE_INLINE = re.compile(r"(?://|%)\s*\**evidence\**\s*:\s*(.+)$", re.IGNORECASE)
BRACKETED = re.compile(r"\[[^\]]*\]")
# `(Fig. 6)` / `Figure 6` is a citation, not a measured value.
CITATION = re.compile(
    r"\b(?:fig(?:ure)?s?\.?|tables?|tab\.|eqs?\.?|equations?|sections?|sec\.)"
    r"\s*\d+(?:\.\d+)?[a-zA-Z]?\b",
    re.IGNORECASE,
)
TYPST_LAYOUT_CALL = re.compile(
    r"(?<![\w])#?\b(?:text|box|block|v|h|pad|align|place|move|scale|rotate|"
    r"columns|stack|grid|table|figure|image|set|show|let|import|include|outline|"
    r"bibliography)\s*\("
)
LATEX_LAYOUT_CALL = re.compile(
    r"\\(?:vspace|hspace|setlength|addtolength|fontsize|rule|scalebox|resizebox|"
    r"parbox|makebox|raisebox|kern|vskip|hskip)\*?(?:\[[^\]]*\])?(?:\{[^{}]*\})+"
)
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
    "typst": re.compile(
        r"^(?:#(?:figure|image|table|align|grid|outline|bibliography)\b)"
    ),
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


def _file_key(path: Path) -> str:
    try:
        return str(path.resolve())
    except OSError:
        return str(path)


def write_stamp(root: Path, result: dict) -> dict:
    """Record that the current bytes passed — the gate's only evidence of a pass.

    `files` maps every checked file (the deliverable plus any Typst `#include`s
    and explicitly listed sources) to its sha256; `sha256` stays the primary
    file's digest for backward compatibility with the phase-8 gate.
    """
    from .tasks import now_iso

    stamp = {
        "file": result["file"],
        "sha256": result["sha256"],
        "claims": result["claims"],
        "when": now_iso(),
    }
    if result.get("files"):
        stamp["files"] = dict(result["files"])
    path = stamp_path(root)
    existing = record(root)
    if (
        existing
        and existing.get("file") == stamp["file"]
        and existing.get("sha256") == stamp["sha256"]
        and existing.get("claims") == stamp["claims"]
        and (existing.get("files") or {}) == (stamp.get("files") or {})
    ):
        return existing  # same bytes and claims: keep the original timestamp/mtime
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(stamp, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return stamp


def covers(root: Path, path: Path, record_: dict | None = None) -> bool:
    """Whether the recorded pass checked this exact file (primary or included)."""
    record_ = record_ if record_ is not None else record(root)
    if record_ is None:
        return False
    files = record_.get("files")
    if isinstance(files, dict) and _file_key(path) in files:
        return True
    primary = str(record_.get("file") or "")
    if primary:
        if primary == str(path):
            return True
        try:
            if Path(primary).resolve() == path.resolve():
                return True
        except OSError:
            pass
    return False


def stale(root: Path, path: Path) -> dict | None:
    """The recorded pass when it no longer describes this file's bytes."""
    record_ = record(root)
    if record_ is None or not path.is_file():
        return None
    expected = ""
    files = record_.get("files")
    if isinstance(files, dict):
        expected = str(files.get(_file_key(path)) or "")
    if not expected and covers(root, path, record_):
        expected = str(record_.get("sha256") or "")
    if not expected:
        return None
    return None if expected == digest(path) else record_


def stale_files(root: Path) -> list[Path]:
    """Every file the recorded pass covered whose bytes changed or went missing."""
    record_ = record(root)
    if record_ is None:
        return []
    files = record_.get("files")
    if isinstance(files, dict) and files:
        out = []
        for raw, expected in files.items():
            path = Path(raw)
            if not path.is_file() or digest(path) != str(expected):
                out.append(path)
        return out
    primary = str(record_.get("file") or "")
    if primary:
        path = Path(primary)
        if not path.is_file() or digest(path) != str(record_.get("sha256") or ""):
            return [path]
    return []


def pass_current(root: Path, path: Path | None = None) -> bool:
    """A recorded pass exists for `path` and every file it covered is unchanged."""
    record_ = record(root)
    if record_ is None:
        return False
    if path is not None and not covers(root, path, record_):
        return False
    return not stale_files(root)


def candidate(root: Path, env: dict | None = None) -> tuple[Path, str]:
    """The source the configured deliverable+format names, whether or not it exists yet."""
    env = env if env is not None else config.load_env(root)
    name = config.deliverable_filename(env)
    fmt = config.deliverable_format_for(env, name) if name else "markdown"
    if not name:  # deliverable=other without a file: fall back to the manuscript name
        name = "MANUSCRIPT.md"
    rel = Path(name)
    in_rh = paths.rh_dir(root) / rel
    at_root = root / rel
    # a path with a directory component (manuscript/main.typ) is a project-dir
    # path and stays at the root; a bare deliverable filename lives in .rh/
    bases = (at_root, in_rh) if rel.parent != Path(".") else (in_rh, at_root)
    for path in bases:
        if path.is_file():
            return path, fmt
    return (bases[0] if paths.rh_dir(root).is_dir() else at_root), fmt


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
    rh = paths.rh_dir(root)
    if configured.parent == rh:
        dirs = [rh, root]
    elif configured.parent == root:
        dirs = [root, rh]
    else:
        dirs = [configured.parent, root]
    for name in ("markdown", "typst", "latex"):
        if name == fmt:
            continue
        for base in dirs:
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
        if not text:
            continue
        if grammar == "markdown" and text.startswith("#"):
            continue
        if grammar == "typst" and TYPST_HEADING.match(text):
            continue
        if grammar == "latex" and LATEX_HEADING.match(text):
            continue
        return False
    return True


def _layout_only(lines: list[str], grammar: str) -> bool:
    """True when every non-blank line is setup/layout, with no prose to check."""
    if grammar not in ("typst", "latex"):
        return False
    for line in lines:
        text = line.strip()
        if not text:
            continue
        if grammar == "typst" and TYPST_DIRECTIVE.match(text):
            continue
        if re.sub(r"[\s\[\](){}:;,.·—\-]", "", _strip_layout(text, grammar)):
            return False
    return True


def _structural(lines: list[str], grammar: str) -> bool:
    """A figure/table/preamble block is not a prose claim."""
    pattern = STRUCTURAL.get(grammar)
    first = next((line.strip() for line in lines if line.strip()), "")
    if pattern and first and pattern.match(first):
        return True
    return _layout_only(lines, grammar)


def _strip_typst_layout(text: str) -> str:
    """Blank out layout/style calls (`#v(-0.35em)`, `text(size: 10.5pt)`) in claims."""
    out: list[str] = []
    pos = 0
    for match in TYPST_LAYOUT_CALL.finditer(text):
        start = match.start()
        if start < pos:
            continue
        depth = 0
        end = len(text)
        for i in range(match.end() - 1, len(text)):
            if text[i] == "(":
                depth += 1
            elif text[i] == ")":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        out.append(text[pos:start])
        out.append(" ")
        pos = end
    out.append(text[pos:])
    return "".join(out)


def _strip_layout(text: str, grammar: str) -> str:
    if grammar == "typst":
        return _strip_typst_layout(text)
    if grammar == "latex":
        return LATEX_LAYOUT_CALL.sub(" ", text)
    return text


def _structural_text(text: str, grammar: str) -> str:
    """Prose/numbers inside a structural block: Typst `[...]` cells and captions."""
    if grammar == "typst":
        parts: list[str] = []
        starts: list[int] = []
        for i, char in enumerate(text):
            if char == "[":
                starts.append(i + 1)
            elif char == "]" and starts:
                parts.append(text[starts.pop() : i])
        content = " ".join(parts)
        if content.strip():
            return content
    return _caption_text(text, grammar)


def _caption_text(text: str, grammar: str) -> str:
    """The caption of a structural figure/table block, where the prose numbers live."""
    if grammar == "typst":
        found = re.search(r"caption\s*:\s*\[(.*?)\]", text, re.DOTALL)
        return found.group(1) if found else text
    if grammar == "latex":
        found = re.search(r"\\caption\s*\{([^{}]*)\}", text, re.DOTALL)
        return found.group(1) if found else text
    return text


def numbers(text: str, grammar: str = "markdown") -> list[str]:
    """Numeric tokens in a claim, minus citations, layout calls and bare years."""
    cleaned = CITATION.sub(" ", BRACKETED.sub(" ", _strip_layout(text, grammar)))
    out: list[str] = []
    for match in NUMBER.finditer(cleaned):
        token = match.group(0)
        if re.fullmatch(r"\d{4}", token) and 1900 <= int(token) <= 2100:
            continue  # a year is a citation, not a measurement
        out.append(token)
    return out


def _number_matches(token: str, found: set[float]) -> bool:
    """Exact float match, or a half-up rounding match at the printed token's precision.

    Integers stay exact (counts, rungs, thresholds); a printed decimal such as
    `1.71` is carried by a full-precision source `1.705299...`.
    """
    try:
        value = Decimal(token)
    except InvalidOperation:
        return False
    if "." not in token and "e" not in token.lower():
        return float(token) in found
    exponent = value.as_tuple().exponent
    if not isinstance(exponent, int) or exponent >= 0:
        return float(token) in found
    try:
        quantum = Decimal(1).scaleb(exponent)
        target = value.quantize(quantum, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return float(token) in found
    for raw in found:
        try:
            if Decimal(str(raw)).quantize(quantum, rounding=ROUND_HALF_UP) == target:
                return True
        except (InvalidOperation, ValueError):
            continue
    return False


def _values(path: Path) -> set[float] | None:
    """Every number in a cited file, by value; None when it cannot be read.

    Binary files (PNG/PDF columns) carry no numeric evidence: scanning their
    bytes with errors=replace would match random digits in compressed data.
    """
    try:
        with path.open("rb") as fh:
            raw = fh.read(MAX_READ)
    except OSError:
        return None
    if b"\x00" in raw[:8192]:
        return set()
    text = raw.decode("utf-8", errors="replace")
    values = {float(t) for t in NUMBER.findall(text)}
    for match in EMBEDDED_NUMBER.finditer(text):
        token = match.group(0)
        before = text[match.start() - 1] if match.start() else ""
        if before.isupper() and "." not in token and "e" not in token.lower():
            continue  # task/result ids such as S189 are not numbers
        values.add(float(token))
    return values


def _result_key(root: Path, path: Path) -> str | None:
    """Key for a cited file under `results/`, else None (other evidence is free form)."""
    try:
        resolved = path.resolve()
        resolved.relative_to((root / "results").resolve())
        return resolved.relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


TYPST_INCLUDE = re.compile(r'#include\s+"([^"]+)"')


def _display(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        try:
            return path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return str(path)


def _grammar_for(path: Path, default: str = "markdown") -> str:
    suffix = path.suffix.lower()
    if suffix == ".typ":
        return "typst"
    if suffix == ".tex":
        return "latex"
    if suffix == ".md":
        return "markdown"
    return default


def _typst_includes(path: Path) -> list[tuple[int, str]]:
    """`(line_no, target)` for every `#include "..."` outside `//` comments."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out: list[tuple[int, str]] = []
    in_block = False
    for line_no, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if in_block:
            if "*/" in stripped:
                in_block = False
                stripped = stripped.split("*/", 1)[1]
            else:
                continue
        if stripped.startswith("//"):
            continue
        if "/*" in stripped and "*/" not in stripped:
            in_block = True
            stripped = stripped.split("/*", 1)[0]
        for match in TYPST_INCLUDE.finditer(stripped):
            out.append((line_no, match.group(1).strip()))
    return out


def _resolve_include(root: Path, source: Path, target: str) -> Path | None:
    """Resolve `#include "target"` relative to the source's dir, symlink target and root."""
    raw = Path(target)
    if raw.is_absolute():
        return raw if raw.is_file() else None
    base = source if source.is_dir() else source.parent
    candidates = [base / raw, root / raw]
    try:
        if source.is_file() or source.is_symlink():
            resolved_parent = source.resolve().parent
            if resolved_parent != base:
                candidates.insert(1, resolved_parent / raw)
    except OSError:
        pass
    seen: set[str] = set()
    for cand in candidates:
        key = str(cand)
        if key in seen:
            continue
        seen.add(key)
        if cand.is_file():
            return cand
    return None


def check(
    root: Path,
    files: list[str] | None = None,
    env: dict | None = None,
) -> dict:
    """Check the deliverable (and any Typst includes or explicit files) against evidence.

    `files` is an optional CLI file list; globs are expanded relative to the
    project root. Typst `#include` targets are expanded recursively, so a
    multi-file paper cannot hide tables/captions with evidence lines.
    """
    env = env if env is not None else config.load_env(root)
    manuscript_path, default_grammar = manuscript(root, env)
    explicit = any(str(f).strip() for f in (files or []))
    if not explicit and not manuscript_path.is_file():
        return {
            "root": str(root),
            "file": str(manuscript_path),
            "format": default_grammar,
            "sources": [],
            "files": {},
            "claims": 0,
            "sha256": "",
            "stamp": None,
            "findings": [],
            "ok": True,
            "message": f"no deliverable source yet ({manuscript_path.name}) — nothing to verify",
        }

    findings: list[dict] = []
    requested: list[Path] = []
    if explicit:
        root_dir = Path(root)
        specs = [str(f).strip() for f in (files or []) if str(f).strip()]
        for spec in specs:
            if any(ch in spec for ch in "*?["):
                pattern = spec if Path(spec).is_absolute() else str(root_dir / spec)
                matches = sorted(glob.glob(pattern))
                if not matches:
                    p = Path(spec) if Path(spec).is_absolute() else root_dir / spec
                    requested.append(p)
                    findings.append(
                        {
                            "type": "missing-file",
                            "file": spec,
                            "line": 0,
                            "path": spec,
                            "message": f"no source file matched {spec}",
                            "rule": 7,
                        }
                    )
                requested.extend(Path(m) for m in matches)
            else:
                p = Path(spec).expanduser()
                requested.append(p if p.is_absolute() else root_dir / p)
    else:
        requested = [manuscript_path]

    sources: list[tuple[Path, str, str]] = []
    seen: set[str] = set()

    def _collect(path: Path, grammar: str, from_file: str = "", line_no: int = 0):
        if not path.is_file():
            findings.append(
                {
                    "type": "missing-file",
                    "file": from_file or _display(path, root),
                    "line": line_no,
                    "path": str(path),
                    "message": (
                        f"included file {path} does not exist"
                        if from_file
                        else f"source file {path} does not exist"
                    ),
                    "rule": 7,
                }
            )
            return
        key = _file_key(path)
        if key in seen:
            return
        seen.add(key)
        sources.append((path, grammar, _display(path, root)))
        if grammar != "typst":
            return
        for inc_line, target in _typst_includes(path):
            inc = _resolve_include(root, path, target)
            if inc is None:
                findings.append(
                    {
                        "type": "missing-file",
                        "file": _display(path, root),
                        "line": inc_line,
                        "path": target,
                        "message": f"Typst #include target {target} does not exist",
                        "rule": 7,
                    }
                )
                continue
            _collect(inc, "typst", from_file=_display(path, root), line_no=inc_line)

    for path in requested:
        _collect(path, _grammar_for(path, default_grammar))

    # Pick the configured deliverable as the primary file when it is among the
    # checked sources, so a pass on a multi-file paper still closes the phase-8 gate.
    default_key = _file_key(manuscript_path) if manuscript_path.is_file() else ""
    primary_path = next(
        (p for p, _, _ in sources if default_key and _file_key(p) == default_key),
        sources[0][0] if sources else (requested[0] if requested else manuscript_path),
    )
    primary_grammar = next(
        (g for p, g, _ in sources if p == primary_path),
        _grammar_for(primary_path, default_grammar),
    )

    claims: list[dict] = []
    for path, grammar, display in sources:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        text = _body(text, grammar)
        for start_line, lines in blocks(text):
            for line_no, claim_lines, cites in _segments(start_line, lines):
                if not claim_lines:
                    # a bare `evidence:` block belongs to the claim above it
                    if cites and claims and claims[-1]["file"] == display:
                        claims[-1]["cites"].extend(cites)
                    continue
                structural = _structural(claim_lines, grammar)
                if _is_heading(claim_lines, grammar):
                    continue
                if structural and not cites:
                    continue  # setup, not a claim; with an evidence line its caption is checked
                claim_text = "\n".join(claim_lines)
                if structural:
                    claim_text = _structural_text(claim_text, grammar)
                claims.append(
                    {
                        "file": display,
                        "path": path,
                        "grammar": grammar,
                        "line": line_no,
                        "text": claim_text,
                        "cites": list(cites),
                    }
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
    source_keys = {_file_key(p) for p, _, _ in sources}

    cache: dict[str, set[float] | None] = {}
    for claim in claims:
        base = {"file": claim["file"], "line": claim["line"]}
        if not claim["cites"]:
            findings.append(
                {
                    **base,
                    "type": "no-evidence",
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
            if path.is_absolute() and _file_key(path) in source_keys:
                continue  # never cite a checked source file itself
            if cite not in cache:
                cache[cite] = _values(path) if path.is_file() else None
            values = cache[cite]
            if values is None:
                missing_any = True
                findings.append(
                    {
                        **base,
                        "type": "missing-file",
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
                        **base,
                        "type": "stale-result",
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
                        **base,
                        "type": "superseded-result" if old else "unregistered-result",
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
            found |= values
        if missing_any:
            continue  # one actionable finding beats one per number
        for token in numbers(claim["text"], claim["grammar"]):
            if not _number_matches(token, found):
                findings.append(
                    {
                        **base,
                        "type": "unmatched-number",
                        "number": token,
                        "cites": list(claim["cites"]),
                        "message": f"{token} appears in none of {', '.join(claim['cites'])}",
                        "rule": 7,
                    }
                )

    files_map = {_file_key(p): digest(p) for p, _, _ in sources}
    hard = [f for f in findings if f["type"] != "no-evidence"]
    sha = files_map.get(_file_key(primary_path), "") if primary_path.is_file() else ""
    record_ = record(root)
    stamp_current = bool(
        record_ and sha and record_.get("sha256") == sha and not stale_files(root)
    )
    return {
        "root": str(root),
        "file": str(primary_path),
        "format": primary_grammar,
        "sources": [display for _, _, display in sources],
        "files": files_map,
        "claims": len(claims),
        "sha256": sha,
        "stamp": {**record_, "current": stamp_current} if record_ else None,
        "findings": findings,
        "ok": not hard,
        "message": "",
    }
