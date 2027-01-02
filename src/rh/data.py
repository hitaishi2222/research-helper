"""Data provenance — `.rh/data.json`.

Every produced number, table or figure is registered with the script that made
it and the datasheet(s) it read. The result, the script and each datasheet are
hashed at registration, so `rh data check` can tell that the *script* changed
after the number was produced — not only that the result file changed.

A new run replaces the old one (`rh data add <new> --replaces OLD --reason …`):
the old file is archived to `.rh/.bak/`, removed from `results/`, and its record
is kept as `superseded` with the reason. A result that is simply wrong, with no
successor, is retired the same way with `rh data drop OLD --reason …` — nothing
learned is thrown away and no stale number sits beside a current one.

`shortcut: hashes are sha256 of the bytes and are reused while (size, mtime) is
unchanged; a re-render that differs only in metadata (PNG timestamps) counts as
changed. Write deterministic outputs.`
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
from pathlib import Path

from . import paths
from .tasks import now_iso

REGISTRY = "data.json"


def registry_path(root: Path) -> Path:
    return paths.rh_dir(root) / REGISTRY


def _abs(root: Path, value: str) -> Path:
    p = Path(str(value)).expanduser()
    return p if p.is_absolute() else root / p


def _rel(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path)


def _is_living_artifact(root: Path, path: Path) -> bool:
    """True for project markdown that is edited every phase (never a datasheet)."""
    try:
        rel = path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    if len(rel.parts) == 1 and rel.name in paths.RH_ARTIFACTS:
        return True
    return bool(
        rel.parts and rel.parts[0] == paths.RH_DIR and rel.suffix.lower() == ".md"
    )


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def _stat(path: Path) -> dict:
    st = path.stat()
    return {"size": st.st_size, "mtime_ns": st.st_mtime_ns}


def _hash(path: Path, expected: str = "", meta: dict | None = None) -> tuple[str, dict]:
    """Hash a file, reusing the recorded digest while size+mtime are unchanged."""
    stat = _stat(path)
    if (
        expected
        and isinstance(meta, dict)
        and meta.get("size") == stat["size"]
        and meta.get("mtime_ns") == stat["mtime_ns"]
    ):
        return expected, stat
    return _sha(path), stat


BATCH_KEYS = (
    "result",
    "script",
    "sources",
    "from",
    "note",
    "task",
    "replaces",
    "reason",
    "reattest",
)


def _truthy(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("1", "true", "yes", "y", "on")


def load_batch_manifest(path: Path) -> list[dict]:
    """Read a batch manifest for `rh data add --batch FILE`.

    Accepts JSON Lines (`.jsonl`/`.ndjson`), a JSON array or `{"entries": [...]}`
    (`.json`), or CSV/TSV with a header row (`.csv`/`.tsv`). Each entry names
    `result` + `script` and optionally `sources`/`from`, `note`, `task`,
    `replaces`, `reason`, `reattest`; in CSV/TSV, `sources` is `;`-separated.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"cannot read batch manifest {path}: {exc}") from exc
    suffix = path.suffix.lower()
    rows: list = []
    if suffix in (".jsonl", ".ndjson"):
        for line_no, line in enumerate(text.splitlines(), 1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no}: invalid JSON ({exc.msg})") from exc
    elif suffix == ".json":
        try:
            loaded = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}: invalid JSON ({exc})") from exc
        if isinstance(loaded, dict):
            loaded = loaded.get("entries")
        if not isinstance(loaded, list):
            raise ValueError(f"{path}: expected a JSON array of entries")
        rows = loaded
    elif suffix in (".csv", ".tsv"):
        delimiter = "\t" if suffix == ".tsv" else ","
        reader = csv.DictReader(text.splitlines(), delimiter=delimiter)
        if reader.fieldnames is None:
            raise ValueError(f"{path}: missing header row")
        for row in reader:
            if not any(str(v or "").strip() for v in row.values()):
                continue
            rows.append({k: v for k, v in row.items() if k})
    else:
        # fall back to JSON Lines for extensionless manifests
        for line_no, line in enumerate(text.splitlines(), 1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"{path}:{line_no}: invalid JSON (use .jsonl/.json/.csv/.tsv) — {exc.msg}"
                ) from exc
    out: list[dict] = []
    for index, raw in enumerate(rows, 1):
        if not isinstance(raw, dict):
            raise ValueError(f"{path}: entry {index} is not an object")
        item = {k: raw[k] for k in raw if k in BATCH_KEYS}
        # `from` is the CLI spelling; sources may be a list, JSON string, or ;-list
        raw_sources = item.get("sources", item.get("from", []))
        if isinstance(raw_sources, str):
            raw_sources = [
                part.strip() for part in raw_sources.split(";") if part.strip()
            ]
        elif raw_sources is None:
            raw_sources = []
        if isinstance(raw_sources, str):
            raw_sources = [raw_sources]
        item["sources"] = [str(s).strip() for s in raw_sources if str(s).strip()]
        item.pop("from", None)
        item["reattest"] = _truthy(item.get("reattest", False))
        for key in ("result", "script", "note", "task", "replaces", "reason"):
            if key in item and item[key] is not None:
                item[key] = str(item[key]).strip()
        out.append(item)
    return out


def no_datasheet_warnings(entries: list[dict]) -> list[str]:
    """Advisory: current results registered with no --from datasheet at all."""
    return [
        f"{e.get('result')}: no datasheet linked — register with --from <file> "
        "when the result reads data"
        for e in entries
        if e.get("state", "current") == "current" and not (e.get("sources") or [])
    ]


class DataStore:
    def __init__(self, root: Path):
        self.root = root
        self.file = registry_path(root)
        self.corrupt = False

    def load(self, *, strict: bool = False) -> dict:
        """Read the registry. A malformed file is never overwritten by a write."""
        self.corrupt = False
        empty = {"version": 1, "entries": []}
        if not self.file.exists():
            return empty
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            if strict:
                raise ValueError(
                    f"{self.file} is not valid JSON ({exc}) — fix it or restore a "
                    "copy from .rh/.bak/; nothing was written"
                )
            self.corrupt = True
            return empty
        if not isinstance(data, dict) or not isinstance(data.get("entries", []), list):
            if strict:
                raise ValueError(
                    f"{self.file} has no `entries` list — nothing was written"
                )
            self.corrupt = True
            return empty
        data.setdefault("entries", [])
        return data

    def save(self, data: dict) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_name(f".{self.file.name}.{os.getpid()}.tmp")
        try:
            tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
            os.replace(tmp, self.file)
        finally:
            tmp.unlink(missing_ok=True)

    @staticmethod
    def _current(data: dict, result: str) -> dict | None:
        return next(
            (
                e
                for e in data["entries"]
                if e.get("result") == result and e.get("state", "current") == "current"
            ),
            None,
        )

    def _retire(self, data: dict, entry: dict, *, by: str, reason: str) -> None:
        """Archive the result file, remove it, and keep its record as superseded.

        A result already missing on disk still retires: the metadata and reason
        are the record, and refusing to drop a missing file trapped the entry.
        """
        oldpath = _abs(self.root, str(entry["result"]))
        archive = ""
        if oldpath.is_file():
            archived = paths.backup_file(self.root, oldpath)
            oldpath.unlink()
            archive = _rel(self.root, archived)
        entry["state"] = "superseded"
        entry["superseded"] = {
            "at": now_iso(),
            "by": by,
            "reason": reason,
            "archive": archive,
        }
        entry["updated_at"] = now_iso()

    @staticmethod
    def _hash_in(
        path: Path,
        expected: str = "",
        meta: dict | None = None,
        cache: dict[str, tuple[str, dict]] | None = None,
    ) -> tuple[str, dict]:
        """`_hash` with a per-batch cache keyed by path + stat (size, mtime)."""
        if expected and isinstance(meta, dict):
            return _hash(path, expected, meta)
        if cache is not None:
            key = str(path)
            stat = _stat(path)
            hit = cache.get(key)
            if (
                hit is not None
                and hit[1].get("size") == stat["size"]
                and hit[1].get("mtime_ns") == stat["mtime_ns"]
            ):
                return hit[0], stat
            digest = _sha(path)
            cache[key] = (digest, stat)
            return digest, stat
        return _hash(path, expected, meta)

    def _add_in(
        self,
        data: dict,
        result: str,
        *,
        script: str,
        sources: list[str] | None = None,
        note: str | None = None,
        task: str | None = None,
        replaces: str = "",
        reason: str = "",
        reattest: bool = False,
        cache: dict[str, tuple[str, dict]] | None = None,
    ) -> tuple[dict, bool]:
        """Validate and register one entry in an already-loaded registry.

        Returns `(entry, existed)`. All failure checks run before any mutation
        (or file archival), so `add_many` can skip a bad row without corrupting
        the in-memory registry.
        """
        rpath = _abs(self.root, result)
        if not rpath.is_file():
            raise ValueError(f"{result} does not exist — register what was produced")
        spath = _abs(self.root, script)
        if not spath.is_file():
            raise ValueError(
                f"script {script} does not exist — a result needs its script"
            )
        rkey = _rel(self.root, rpath)
        existing = self._current(data, rkey)
        known = existing is not None
        if sources is None and existing is not None:
            sources = list(existing.get("sources") or [])
        srcs = [s for s in (sources or []) if str(s).strip()]
        for src in srcs:
            spath_src = _abs(self.root, src)
            if not spath_src.is_file():
                raise ValueError(f"datasheet {src} does not exist")
            if _is_living_artifact(self.root, spath_src):
                raise ValueError(
                    f"datasheet {src} is a living artifact edited during the project — "
                    "register only immutable result/data files with --from and name the "
                    "living record in --note"
                )

        retired = next(
            (
                e
                for e in data["entries"]
                if e.get("result") == rkey and e.get("state") == "superseded"
            ),
            None,
        )
        if retired is not None:
            raise ValueError(
                f"{result} was superseded by {retired['superseded']['by'] or 'a drop'} — "
                "a retired path is not reused; write this run to a new file and register that"
            )
        digest, rmeta = _hash(rpath)
        if not known and reattest:
            raise ValueError(
                f"{result} is not registered — nothing to re-attest; add it normally"
            )
        if known and existing.get("sha256") != digest:
            raise ValueError(
                f"{result} changed since it was registered — write each run to its own "
                f"file, then `rh data add <new> --replaces {rkey} --reason '...'`; "
                "an overwritten result has no provenance"
            )
        if known and reattest and not str(reason).strip():
            raise ValueError(
                "--reattest needs --reason: say what changed in the script or "
                "datasheet, so the record keeps why the same bytes are re-attested"
            )
        old = None
        if replaces:
            oldkey = _rel(self.root, _abs(self.root, replaces))
            if oldkey == rkey:
                raise ValueError(
                    "a new run must write its own file: register it separately and "
                    "pass --replaces <old file>"
                )
            old = self._current(data, oldkey)
            if old is None:
                raise ValueError(f"{replaces} is not registered — `rh data ls`")
            if not str(reason).strip():
                raise ValueError(
                    f"--replaces {replaces} needs --reason: say what the old run got "
                    "wrong, so the record keeps it"
                )

        script_digest, smeta = self._hash_in(spath, cache=cache)
        source_hashes: dict[str, str] = {}
        source_meta: dict[str, dict] = {}
        for src in srcs:
            key = _rel(self.root, _abs(self.root, src))
            source_hashes[key], source_meta[key] = self._hash_in(
                _abs(self.root, src), cache=cache
            )

        # All validation passed; now mutate the loaded registry (and archive the
        # replaced file, if any).
        if old is not None:
            self._retire(data, old, by=rkey, reason=str(reason).strip())
        entry = existing
        if note is None:
            note = entry.get("note", "") if entry is not None else ""
        if task is None:
            task = entry.get("task", "") if entry is not None else ""
        if entry is None:
            entry = {"result": rkey, "state": "current", "registered_at": now_iso()}
            data["entries"].append(entry)
        if known and (
            entry.get("script_sha256") != script_digest
            or (entry.get("source_sha256") or {}) != source_hashes
        ):
            # A script/datasheet edit after the run: keep the prior attestation
            # visible instead of overwriting it silently.
            history = entry.get("provenance")
            if not isinstance(history, list):
                history = []
                entry["provenance"] = history
            history.append(
                {
                    "at": now_iso(),
                    "kind": "reattest" if reattest else "repin",
                    "reason": str(reason).strip(),
                    "script": entry.get("script", ""),
                    "script_sha256": entry.get("script_sha256", ""),
                    "source_sha256": entry.get("source_sha256") or {},
                }
            )
        entry.update(
            {
                "script": _rel(self.root, spath),
                "sources": list(source_hashes),
                "note": str(note or ""),
                "task": str(task or ""),
                "sha256": digest,
                "script_sha256": script_digest,
                "source_sha256": source_hashes,
                "bytes": rpath.stat().st_size,
                "meta": {
                    "result": rmeta,
                    "script": smeta,
                    "sources": source_meta,
                },
                "updated_at": now_iso(),
            }
        )
        return entry, known

    @paths.serialized
    def add(
        self,
        result: str,
        *,
        script: str,
        sources: list[str] | None = None,
        note: str | None = None,
        task: str | None = None,
        replaces: str = "",
        reason: str = "",
        reattest: bool = False,
    ) -> dict:
        """Register `result` with its script and datasheets; optionally replace a run.

        `reattest` re-registers the *same* result bytes after its script or a
        datasheet changed (an assert added, a docstring, a speed-up): the old
        hashes move into `provenance` with the reason, so the record shows a
        re-attestation rather than a silent rewrite.
        """
        data = self.load(strict=True)
        entry, _known = self._add_in(
            data,
            result,
            script=script,
            sources=sources,
            note=note,
            task=task,
            replaces=replaces,
            reason=reason,
            reattest=reattest,
        )
        self.save(data)
        return entry

    @paths.serialized
    def add_many(self, items: list[dict]) -> dict:
        """Register a batch of entries with one load, one save and cached hashes.

        Each row is the same shape as `rh data add --batch`: `result`, `script`,
        optional `sources`/`from`, `note`, `task`, `replaces`, `reason`, `reattest`.
        Valid rows are saved together; invalid rows are reported in `errors` and
        never abort the rest of the batch.
        """
        data = self.load(strict=True)
        cache: dict[str, tuple[str, dict]] = {}
        added: list[dict] = []
        updated: list[dict] = []
        errors: list[dict] = []
        for index, raw in enumerate(items):
            if not isinstance(raw, dict):
                errors.append(
                    {"index": index, "result": "", "error": "entry is not an object"}
                )
                continue
            result = str(raw.get("result") or raw.get("file") or "").strip()
            script = str(raw.get("script") or "").strip()
            raw_sources = raw.get("sources", raw.get("from", []))
            if isinstance(raw_sources, str):
                sources = [
                    part.strip() for part in raw_sources.split(";") if part.strip()
                ]
            elif raw_sources:
                sources = [str(s).strip() for s in raw_sources if str(s).strip()]
            else:
                sources = None
            try:
                if not result:
                    raise ValueError("entry needs `result`")
                if not script:
                    raise ValueError(f"{result}: entry needs `script`")
                entry, existed = self._add_in(
                    data,
                    result,
                    script=script,
                    sources=sources,
                    note=raw.get("note"),
                    task=raw.get("task"),
                    replaces=str(raw.get("replaces") or ""),
                    reason=str(raw.get("reason") or ""),
                    reattest=_truthy(raw.get("reattest", False)),
                    cache=cache,
                )
            except (ValueError, TypeError, KeyError, OSError) as exc:
                errors.append({"index": index, "result": result, "error": str(exc)})
                continue
            (updated if existed else added).append(entry)
        if added or updated:
            self.save(data)
        return {
            "ok": not errors,
            "count": len(added) + len(updated),
            "added": added,
            "updated": updated,
            "errors": errors,
        }

    @paths.serialized
    def drop(self, result: str, *, reason: str) -> dict:
        """Retire a wrong result that has no successor, keeping the record and reason."""
        data = self.load(strict=True)
        rkey = _rel(self.root, _abs(self.root, result))
        entry = self._current(data, rkey)
        if entry is None:
            raise ValueError(f"{result} is not registered — `rh data ls`")
        if not str(reason).strip():
            raise ValueError(
                "rh data drop needs --reason: say why the result is retired"
            )
        self._retire(data, entry, by="", reason=str(reason).strip())
        self.save(data)
        return entry

    def entry_problems(self, e: dict) -> list[str]:
        """Why one current entry no longer holds: result, script and datasheet hashes."""
        result = str(e.get("result") or "")
        meta = e.get("meta") or {}
        problems: list[str] = []
        path = _abs(self.root, result)
        if not path.is_file():
            problems.append(f"{result}: registered but missing")
        else:
            digest, _ = _hash(path, str(e.get("sha256") or ""), meta.get("result"))
            if not e.get("sha256") or digest != e.get("sha256"):
                problems.append(
                    f"{result}: changed since it was registered — a new run needs "
                    f"`rh data add <new> --replaces {result} --reason '...'`"
                )
        script = str(e.get("script") or "")
        spath = _abs(self.root, script) if script else None
        if spath is None or not spath.is_file():
            problems.append(f"{result}: producing script missing ({script or 'none'})")
        elif not e.get("script_sha256"):
            problems.append(
                f"{result}: script hash not pinned (registered by an older rh) — "
                f"re-run `rh data add {result} --script {script}` to pin it"
            )
        else:
            digest, _ = _hash(spath, str(e.get("script_sha256")), meta.get("script"))
            if digest != e["script_sha256"]:
                problems.append(
                    f"{result}: script {script} changed since this result was "
                    "produced — re-run it and register the new result"
                )
        source_hashes = e.get("source_sha256") or {}
        for src in e.get("sources") or []:
            spath = _abs(self.root, str(src))
            if not spath.is_file():
                problems.append(f"{result}: datasheet missing ({src})")
                continue
            expected = source_hashes.get(str(src))
            if not expected:
                problems.append(
                    f"{result}: datasheet hash not pinned ({src}) — re-run "
                    f"`rh data add {result} --script {e.get('script') or '<script>'} "
                    f"--from {src}`"
                )
                continue
            digest, _ = _hash(
                spath, str(expected), (meta.get("sources") or {}).get(str(src))
            )
            if digest != expected:
                problems.append(
                    f"{result}: datasheet {src} changed since this result was "
                    "produced — the result no longer follows from today's data"
                )
        return problems

    def iter_check(self):
        """Stream a check: yield `(kind, payload)` events as they are discovered.

        `kind` is `entries` (the full registry list, first), `problem` (one
        broken-link message) or `unregistered` (one result path). The memory
        cost stays at the registry plus one result path; a caller can print
        findings as they arrive instead of collecting them all.
        """
        data = self.load()
        yield "entries", data["entries"]
        current = [e for e in data["entries"] if e.get("state", "current") == "current"]
        for e in current:
            for problem in self.entry_problems(e):
                yield "problem", problem
        registered = {str(e.get("result")) for e in current}
        results = self.root / "results"
        if results.is_dir():
            for f in sorted(results.rglob("*")):
                if not f.is_file() or f.name.startswith("."):
                    continue
                rel = _rel(self.root, f)
                if rel not in registered:
                    yield "unregistered", rel

    def check(self) -> dict:
        """Every current entry's links and hashes, plus results files nobody registered."""
        entries: list[dict] = []
        problems: list[str] = []
        unregistered: list[str] = []
        for kind, payload in self.iter_check():
            if kind == "entries":
                entries = payload
            elif kind == "problem":
                problems.append(payload)
            elif kind == "unregistered":
                unregistered.append(payload)
        warnings = no_datasheet_warnings(entries)
        return {
            "ok": not problems and not unregistered,
            "clean": not problems and not unregistered,
            "blocking": bool(problems),
            "exit_code": 1 if problems else (2 if unregistered else 0),
            "entries": entries,
            "problems": problems,
            "unregistered": unregistered,
            "warnings": warnings,
        }
