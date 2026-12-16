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

import hashlib
import json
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
        self.file.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")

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
        if sources is None and existing is not None:
            sources = list(existing.get("sources") or [])
        srcs = [s for s in (sources or []) if str(s).strip()]
        for src in srcs:
            if not _abs(self.root, src).is_file():
                raise ValueError(f"datasheet {src} does not exist")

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
            self._retire(data, old, by=rkey, reason=str(reason).strip())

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
        entry = existing
        known = entry is not None
        if note is None:
            note = entry.get("note", "") if known else ""
        if task is None:
            task = entry.get("task", "") if known else ""
        if entry is None:
            if reattest:
                raise ValueError(
                    f"{result} is not registered — nothing to re-attest; add it normally"
                )
            entry = {"result": rkey, "state": "current", "registered_at": now_iso()}
            data["entries"].append(entry)
        elif entry.get("sha256") != digest:
            raise ValueError(
                f"{result} changed since it was registered — write each run to its own "
                f"file, then `rh data add <new> --replaces {rkey} --reason '...'`; "
                "an overwritten result has no provenance"
            )
        elif reattest and not str(reason).strip():
            raise ValueError(
                "--reattest needs --reason: say what changed in the script or "
                "datasheet, so the record keeps why the same bytes are re-attested"
            )
        script_digest, smeta = _hash(spath)
        source_hashes: dict[str, str] = {}
        source_meta: dict[str, dict] = {}
        for src in srcs:
            key = _rel(self.root, _abs(self.root, src))
            source_hashes[key], source_meta[key] = _hash(_abs(self.root, src))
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
        self.save(data)
        return entry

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

    def check(self) -> dict:
        """Every current entry's links and hashes, plus results files nobody registered."""
        data = self.load()
        problems: list[str] = []
        current = [e for e in data["entries"] if e.get("state", "current") == "current"]
        for e in current:
            problems.extend(self.entry_problems(e))
        registered = {str(e.get("result")) for e in current}
        results = self.root / "results"
        unregistered = (
            sorted(
                _rel(self.root, f)
                for f in results.rglob("*")
                if f.is_file() and not f.name.startswith(".")
            )
            if results.is_dir()
            else []
        )
        unregistered = [r for r in unregistered if r not in registered]
        return {
            "ok": not problems and not unregistered,
            "entries": data["entries"],
            "problems": problems,
            "unregistered": unregistered,
        }
