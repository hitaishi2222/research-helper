"""Workflow diagram — the agent-authored `.rh/workflow.drawio` (preferred) or
`.rh/workflow.mmd`, rendered.

The file belongs to the agent (Orchestrator, Researcher or Graphiker); this module
only reads and renders it — ASCII when a renderer is installed, a built-in text
view otherwise, and a PNG export of the drawio source. It never creates or
overwrites the diagram, so the project's own graph stays its own.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from . import ui

# draw.io CLI (`drawio` / `draw.io`): the native, editable source.
DRAWIO_BINS = ("drawio", "draw.io")

ASCII_TOOLS: dict[str, dict] = {
    "bm": {"bins": ("bm", "beautiful-mermaid"), "argv": ["{bin}", "ascii", "{file}"]},
    # AlexanderGrooff/mermaid-ascii (Go)
    "mermaid-ascii": {
        "bins": ("mermaid-ascii",),
        "argv": ["{bin}", "-f", "{file}", "-y", "2"],
    },
    "mermansi": {
        "bins": ("mermansi",),
        "argv": ["{bin}", "--file", "{file}", "--concise"],
    },
    "mermaid2term": {"bins": ("mermaid2term",), "argv": ["{bin}", "{file}"]},
    "merx": {"bins": ("merx",), "argv": ["{bin}", "render", "{file}", "--ascii"]},
    "ma": {"bins": ("ma",), "argv": ["{bin}", "{file}"]},
}

# svg/png renderers, same idea: first installed one wins.
DIAGRAM_TOOLS: dict[str, dict] = {
    "bm": {
        "bins": ("bm", "beautiful-mermaid"),
        "argv": ["{bin}", "render", "-f", "{fmt}", "-o", "{out}", "{file}"],
    },
    "mmdr": {
        "bins": ("mmdr",),
        "argv": ["{bin}", "-i", "{file}", "-o", "{out}", "-e", "{fmt}", "-t", "dark"],
    },
    "mmdc": {
        "bins": ("mmdc",),
        "argv": ["{bin}", "-i", "{file}", "-o", "{out}", "-t", "dark"],
    },
}

# Options the CLI merely *suggests* when no renderer is installed — the user
# decides which to run, if any. The npx variants change nothing globally:
# they download to the npm cache on first run. Never executed automatically.
ASCII_TOOL_INSTALL = {
    "bm": "npm i -g beautiful-mermaid-cli",
    "mermaid-ascii": "go install github.com/AlexanderGrooff/mermaid-ascii@latest (or releases page)",
    "mermansi": "cargo install mermansi",
    "mermaid2term": "npm i -g mermaid2term",
    "merx": "npm i -g @wuwe1/merx",
    "ma": "cargo install --git https://github.com/Sixeight/ma",
}
ASCII_NO_INSTALL = {
    "bm": "npx -y beautiful-mermaid-cli ascii workflow.mmd   # no global install; downloads to the npm cache",
    "mermaid2term": "npx -y mermaid2term workflow.mmd       # no global install; downloads to the npm cache",
}


def find_bin(names) -> str | None:
    """First command from `names` that is on PATH (aliases share one renderer)."""
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def drawio_bin() -> str | None:
    """The draw.io CLI, or None when it is not installed."""
    return find_bin(DRAWIO_BINS)


def source(root: Path) -> tuple[Path | None, str]:
    """The diagram source that exists: drawio first, then mermaid."""
    from . import paths

    rh = paths.rh_dir(root)
    for name, kind in (("workflow.drawio", "drawio"), ("workflow.mmd", "mermaid")):
        f = rh / name
        if f.is_file() and f.stat().st_size > 0:
            return f, kind
    return None, ""


def export_drawio(
    root: Path, src: Path, *, fmt: str = "png", out_name: str = "workflow"
) -> tuple[Path | None, str]:
    """Export the drawio source to `.rh/<out_name>.<fmt>`; the CLI never edits the source."""
    from . import paths

    binary = drawio_bin()
    if not binary:
        return (
            None,
            "draw.io CLI not installed (drawio) — install it or keep the .mmd source",
        )
    out = paths.rh_dir(root) / f"{out_name}.{fmt}"
    out.unlink(missing_ok=True)
    argv = [binary, "--export", "--format", fmt, "--output", str(out), str(src)]
    try:
        proc = subprocess.run(
            argv, capture_output=True, text=True, timeout=180, check=False
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return None, f"drawio: {exc}"
    if proc.returncode == 0 and out.exists() and out.stat().st_size > 0:
        return out, "exported with drawio"
    detail = (proc.stderr or proc.stdout or "no output").strip()[:200]
    return None, f"drawio: {detail}"


def ascii_tools() -> list[str]:
    """Installed ASCII renderers, in priority order."""
    return [t for t, spec in ASCII_TOOLS.items() if find_bin(spec["bins"])]


def diagram_tools() -> list[str]:
    """Installed svg/png renderers, in priority order."""
    return [t for t, spec in DIAGRAM_TOOLS.items() if find_bin(spec["bins"])]


def tool_installed(name: str) -> bool:
    spec = ASCII_TOOLS.get(name) or DIAGRAM_TOOLS.get(name) or {}
    return bool(spec and find_bin(spec["bins"]))


def _argv(
    spec: dict, *, file: Path, out: Path | None = None, fmt: str = "svg"
) -> list[str]:
    parts = {
        "bin": find_bin(spec["bins"]) or spec["bins"][0],
        "file": str(file),
        "out": str(out or ""),
        "fmt": fmt,
    }
    return [part.format(**parts) for part in spec["argv"]]


def render_ascii(root: Path, mermaid_src: str) -> tuple[str | None, str | None]:
    """Render mermaid source as terminal art via the best installed tool.

    Returns (art, tool). Installed renderers win in priority order (`bm` first);
    if none is installed, or its canvas is wider than the terminal, the
    built-in text view is used instead. The transient .mmd lives in .rh/tmp/;
    the caller owns any saved artifact.
    """
    tools = ascii_tools()
    from . import paths

    tmp = paths.rh_dir(root) / "tmp" / "workflow-ascii.mmd"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(mermaid_src, encoding="utf-8")
    limit = max(shutil.get_terminal_size((100, 24)).columns, 100)
    rejects = []
    for tool in tools:
        argv = _argv(ASCII_TOOLS[tool], file=tmp)
        try:
            proc = subprocess.run(
                argv, capture_output=True, text=True, timeout=30, check=False
            )
        except (subprocess.TimeoutExpired, OSError):
            continue
        if proc.returncode != 0 or not proc.stdout.strip():
            rejects.append(f"{tool} failed")
            continue
        art = proc.stdout.rstrip()
        widest = max((len(line) for line in art.splitlines()), default=0)
        if widest <= limit:
            return art, tool
        # a 300-column canvas is unreadable in a terminal: keep it for --svg,
        # show the compact built-in view here.
        rejects.append(f"{tool} output {widest} cols wide")
    art = render_text_graph(mermaid_src)
    if not art:
        return None, tools[0] if tools else None
    note = f"built-in — {rejects[0]} > {limit} cols" if rejects else "built-in"
    return art, note


def render_via(tool: str, mermaid: str) -> str | None:
    try:
        proc = subprocess.run(
            [tool],
            input=mermaid,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return proc.stdout if proc.returncode == 0 else None
    except (subprocess.TimeoutExpired, OSError):
        return None


def render_image(
    root: Path, mermaid_src: str, *, fmt: str = "svg", out_name: str = "workflow"
) -> tuple[Path | None, str]:
    """Render mermaid source to an svg/png artifact with the best installed tool.

    The transient .mmd goes to .rh/tmp/ — the CLI NEVER writes
    .rh/workflow.mmd, that file belongs to the agent alone.
    Returns (image_path, message).
    """
    from . import paths

    tools = diagram_tools()
    if not tools:
        return None, "no renderer installed (bm / mmdr / mmdc)"
    rh = paths.rh_dir(root)
    mmd = rh / "tmp" / f"{out_name}.mmd"
    mmd.parent.mkdir(parents=True, exist_ok=True)
    mmd.write_text(mermaid_src, encoding="utf-8")
    out = rh / f"{out_name}.{fmt}"
    errors = []
    for tool in tools:
        out.unlink(missing_ok=True)
        try:
            proc = subprocess.run(
                _argv(DIAGRAM_TOOLS[tool], file=mmd, out=out, fmt=fmt),
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError) as e:
            errors.append(f"{tool}: {e}")
            continue
        if proc.returncode == 0 and out.exists() and out.stat().st_size > 0:
            return out, f"rendered with {tool}"
        errors.append(
            f"{tool}: {(proc.stderr or proc.stdout or 'no output').strip()[:160]}"
        )
    return None, " | ".join(errors)


# --- built-in text view (no external renderer needed) -------------------------
# Deliberately a *reading* of the graph, not a pixel replica: complex mermaid
# syntax (styling, links, nested subgraphs) is ignored rather than guessed at.

_NODE_RE = re.compile(
    r"^\s*(?!subgraph\b|end\b|classDef\b|class\b|flowchart\b|graph\b|direction\b)"
    r'([A-Za-z_][\w-]*)\s*(?:\[\(?|\(\[|\{|\(|\[)\s*"?(.*?)"?\s*(?:\)?\]|\]\)|\}|\)|\])'
    r"\s*(?:[ \t]*:::[ \t]*([\w-]+))?\s*$"
)
_EDGE_RE = re.compile(
    r"^\s*([A-Za-z_][\w-]*)\s*(?:-->|-\.->|==>|---|--)\s*(?:\|[^|]*\|\s*)?([A-Za-z_][\w-]*)\s*$"
)
_SUBGRAPH_RE = re.compile(r'^\s*subgraph\s+([\w-]+)\s*(?:\["?([^"\]]*)"?\])?')
_GLYPH = {
    "done": "☑",
    "complete": "☑",
    "next": "▶",
    "working": "▶",
    "gate": "◆",
    "cond": "◇",
    "todo": "○",
    "dead": "⊘",
    "cancelled": "⊘",
}


def _plain(label: str) -> str:
    label = label.replace("<br/>", " · ").replace("<br>", " · ")
    for a, b in (("&gt;", ">"), ("&lt;", "<"), ("&amp;", "&"), ("&quot;", '"')):
        label = label.replace(a, b)
    return label.strip()


def parse_graph(src: str) -> dict:
    nodes: dict[str, dict] = {}
    edges: list[tuple[str, str]] = []
    groups: list[tuple[str, list[str]]] = [("", [])]
    for raw in src.splitlines():
        line = raw.strip()
        if not line or line.startswith("%%"):
            continue
        if m := _SUBGRAPH_RE.match(line):
            groups.append((_plain(m.group(2) or m.group(1)), []))
            continue
        if line == "end":
            if len(groups) > 1:
                groups.append(("", []))
            continue
        if m := _EDGE_RE.match(line):
            edges.append((m.group(1), m.group(2)))
            continue
        if m := _NODE_RE.match(line):
            node_id, label, cls = m.group(1), _plain(m.group(2)), m.group(3) or "todo"
            nodes[node_id] = {"id": node_id, "label": label, "cls": cls}
            groups[-1][1].append(node_id)
    for a, b in edges:  # edges may declare nodes implicitly
        for nid in (a, b):
            nodes.setdefault(nid, {"id": nid, "label": nid, "cls": "todo"})
    return {"nodes": nodes, "edges": edges, "groups": groups}


def _wrap(text: str, width: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines or [""]


def render_text_graph(src: str, width: int = 88) -> str:
    """Built-in ASCII view: groups → nodes (state glyph + label), then edges."""
    g = parse_graph(src)
    nodes, edges = g["nodes"], g["edges"]
    if not nodes:
        return ""
    out = [f"{len(nodes)} nodes · {len(edges)} edges (built-in text view)"]
    for title, ids in g["groups"]:
        ids = [i for i in ids if i in nodes]
        if not ids:
            continue
        if title:
            out.append("")
            out.append(ui.colorize(f"── {title}", ui.BOLD))
        for nid in ids:
            n = nodes[nid]
            head = f"  {_GLYPH.get(n['cls'], '○')} {nid:5} "
            wrapped = _wrap(n["label"], width - len(head))
            out.append(head + wrapped[0])
            out += [" " * len(head) + w for w in wrapped[1:]]
    tails = [(a, b) for a, b in edges if a in nodes and b in nodes]
    if tails:
        out.append("")
        out.append(ui.colorize("── flows", ui.BOLD))
        by_src: dict[str, list[str]] = {}
        for a, b in tails:
            by_src.setdefault(a, []).append(b)
        for a, targets in by_src.items():
            out.append(f"  {a} → {', '.join(targets)}")
    out.append("")
    out.append(
        ui.colorize(
            "  ☑ done · ▶ current/next · ◆ gate · ◇ conditional · ○ todo", ui.DIM
        )
    )
    return "\n".join(out)
