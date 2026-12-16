"""Cross-project knowledge — mistakes, learnings, instructions, solution maps.

One SQLite DB in the user's config dir (`$XDG_CONFIG_HOME/rh-cli/knowledge.db`,
fallback `~/.config/rh-cli/knowledge.db`; `RH_LEARN_DB` overrides — tests use
it). It is deliberately *not* in any project: entries are topic/domain scoped,
so what `photonics` taught one project is there for the next. Project markdown
stays project markdown; this DB is the universal record agents write to.

SQLite rather than TinyDB: the same serverless, single-file, local model, but
with indexes, concurrent-writer safety (WAL + busy timeout) and typed columns for
the counts `rh learn topics` reports — two panes writing at once is the normal
case here, and TinyDB rewrites the whole JSON file per write.

`tastes` holds the user's coding taste — one rule per row, asked about and
confirmed per project, never applied on the system's own assumption.

Entries are terse by construction: short structured fields, a warning past
280 chars on the one-line fields. Agents may `edit` an entry they got wrong
and `retire` one that is superseded (with a reason) — there is no delete:
removing knowledge is the user's, at the file level.

`shortcut: substring LIKE search, not FTS5 — when the DB grows past ~10k rows
with ranking needs, add an FTS5 index over the same columns.`
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .tasks import now_iso

KINDS = ("mistake", "learning", "instruction", "map")
ENTRY_KINDS = ("mistake", "learning", "instruction")
TABLES = {
    "mistake": "mistakes",
    "learning": "learnings",
    "instruction": "instructions",
    "map": "map",
}
WARN_LEN = 280


def db_path() -> Path:
    override = os.environ.get("RH_LEARN_DB")
    if override:
        return Path(override).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base).expanduser() if base else Path.home() / ".config"
    return root / "rh-cli" / "knowledge.db"


def slugify_topic(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(value).strip().lower()).strip("-")


def _norm_text(value: str) -> str:
    return re.sub(r"\s+", " ", str(value).strip().lower())


def _norm_tags(tags: list[str] | None) -> list[str]:
    out: list[str] = []
    for raw in tags or []:
        for piece in str(raw).split(","):
            tag = piece.strip().lower()
            if tag and tag not in out:
                out.append(tag)
    return out


SCHEMA = """
CREATE TABLE IF NOT EXISTS mistakes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT NOT NULL, title TEXT NOT NULL,
    detail TEXT NOT NULL, fix TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '',
    origin TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'active',
    retire_reason TEXT NOT NULL DEFAULT '', superseded_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS learnings (
    id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT NOT NULL, title TEXT NOT NULL,
    detail TEXT NOT NULL, fix TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '',
    origin TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'active',
    retire_reason TEXT NOT NULL DEFAULT '', superseded_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS instructions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT NOT NULL, title TEXT NOT NULL,
    detail TEXT NOT NULL, fix TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '',
    origin TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'active',
    retire_reason TEXT NOT NULL DEFAULT '', superseded_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS map (
    id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT NOT NULL, problem TEXT NOT NULL,
    approach TEXT NOT NULL DEFAULT '', steps TEXT NOT NULL DEFAULT '[]',
    variations TEXT NOT NULL DEFAULT '[]',
    tags TEXT NOT NULL DEFAULT '', origin TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'active', retire_reason TEXT NOT NULL DEFAULT '',
    superseded_by TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tastes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT NOT NULL,
    rule TEXT NOT NULL, why TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '', origin TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_tastes_topic ON tastes(topic);
CREATE TABLE IF NOT EXISTS links (
    mistake_id INTEGER NOT NULL REFERENCES mistakes(id),
    learning_id INTEGER NOT NULL REFERENCES learnings(id),
    PRIMARY KEY (mistake_id, learning_id));
CREATE INDEX IF NOT EXISTS idx_mistakes_topic ON mistakes(topic);
CREATE INDEX IF NOT EXISTS idx_learnings_topic ON learnings(topic);
CREATE INDEX IF NOT EXISTS idx_instructions_topic ON instructions(topic);
CREATE INDEX IF NOT EXISTS idx_map_topic ON map(topic);
"""


class KnowledgeStore:
    def __init__(self, path: Path | None = None):
        self.path = path or db_path()

    @contextmanager
    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(SCHEMA)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # -- row shaping ---------------------------------------------------------

    @staticmethod
    def _row(kind: str, row: sqlite3.Row) -> dict:
        d = dict(row)
        d["kind"] = kind
        d["tags"] = [t for t in (d.get("tags") or "").split(",") if t]
        if kind == "map":
            d["steps"] = json.loads(d.get("steps") or "[]")
            d["variations"] = json.loads(d.get("variations") or "[]")
            d["open"] = not d["steps"]
            d["title"] = d.get("problem") or ""
        return d

    def _get_row(self, conn, kind: str, ident: int) -> dict:
        row = conn.execute(
            f"SELECT * FROM {TABLES[kind]} WHERE id=?", (ident,)
        ).fetchone()
        if row is None:
            raise KeyError(f"no {kind} #{ident} — `rh learn {kind}s` lists them")
        return self._row(kind, row)

    def get(self, kind: str, ident: int) -> dict:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        with self._connect() as conn:
            return self._get_row(conn, kind, int(ident))

    def _duplicate(self, conn, kind: str, topic: str, key_text: str) -> dict | None:
        """An active row in this topic whose normalized title/problem matches."""
        col = "problem" if kind == "map" else "title"
        target = _norm_text(key_text)
        for row in conn.execute(
            f"SELECT id, {col} AS t FROM {TABLES[kind]} WHERE topic=? AND state='active'",
            (topic,),
        ):
            if _norm_text(row["t"]) == target:
                return {"kind": kind, "id": row["id"], "title": row["t"]}
        return None

    @staticmethod
    def _warnings(kind: str, fields: dict) -> list[str]:
        out = []
        for name in ("title", "detail", "fix", "problem", "rule"):
            val = str(fields.get(name) or "")
            if len(val) > WARN_LEN:
                out.append(
                    f"{name} is {len(val)} chars — keep entries minimal "
                    f"(~{WARN_LEN}); split detail into a linked learning/map row"
                )
        return out

    # -- taste ---------------------------------------------------------------

    @staticmethod
    def _taste_row(row: sqlite3.Row) -> dict:
        d = dict(row)
        d["tags"] = [t for t in (d.get("tags") or "").split(",") if t]
        return d

    def _get_taste(self, conn, ident: int) -> dict:
        row = conn.execute("SELECT * FROM tastes WHERE id=?", (int(ident),)).fetchone()
        if row is None:
            raise KeyError(f"no taste #{ident} — `rh taste` lists them")
        return self._taste_row(row)

    def add_taste(
        self,
        topic: str,
        rule: str,
        *,
        why: str = "",
        tags: list[str] | None = None,
        origin: str = "",
    ) -> dict:
        """One coding preference under a topic slug; never applied without asking."""
        topic = slugify_topic(topic)
        if not topic:
            raise ValueError("--topic is required (a domain slug, e.g. python)")
        if not str(rule).strip():
            raise ValueError("a taste needs its one-line rule")
        now = now_iso()
        with self._connect() as conn:
            dup = None
            target = _norm_text(rule)
            for row in conn.execute(
                "SELECT id, rule FROM tastes WHERE topic=?", (topic,)
            ):
                if _norm_text(row["rule"]) == target:
                    dup = {"id": row["id"], "rule": row["rule"]}
            cur = conn.execute(
                "INSERT INTO tastes (topic,rule,why,tags,origin,created_at,updated_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (
                    topic,
                    rule.strip(),
                    why.strip(),
                    ",".join(_norm_tags(tags)),
                    origin.strip(),
                    now,
                    now,
                ),
            )
            entry = self._get_taste(conn, cur.lastrowid)
        return {
            "entry": entry,
            "duplicate": dup,
            "warnings": self._warnings("taste", {"rule": entry["rule"]}),
        }

    def list_tastes(self, *, topic: str = "") -> list[dict]:
        sql = "SELECT * FROM tastes WHERE 1=1"
        params: list = []
        if topic:
            sql += " AND topic=?"
            params.append(slugify_topic(topic))
        sql += " ORDER BY topic, id"
        with self._connect() as conn:
            return [self._taste_row(r) for r in conn.execute(sql, params)]

    def edit_taste(self, ident: int, **fields) -> dict:
        """Correct a taste in place: rule/why/topic/tags/origin."""
        bad = set(fields) - {"rule", "why", "topic", "tags", "origin"}
        if bad:
            raise ValueError(f"cannot edit taste field(s): {', '.join(sorted(bad))}")
        updates = {k: v for k, v in fields.items() if v is not None}
        if not updates:
            raise ValueError("nothing to edit — pass --rule/--why/--topic/--tag/--from")
        if "topic" in updates:
            updates["topic"] = slugify_topic(updates["topic"])
            if not updates["topic"]:
                raise ValueError("--topic must not be empty")
        if "tags" in updates:
            updates["tags"] = ",".join(_norm_tags(updates.pop("tags")))
        for k in list(updates):
            if k not in ("topic", "tags"):
                updates[k] = str(updates[k]).strip()
        if "rule" in updates and not updates["rule"]:
            raise ValueError("--rule must not be empty")
        with self._connect() as conn:
            self._get_taste(conn, int(ident))
            sets = ", ".join(f"{k}=?" for k in updates) + ", updated_at=?"
            conn.execute(
                f"UPDATE tastes SET {sets} WHERE id=?",
                (*updates.values(), now_iso(), int(ident)),
            )
            entry = self._get_taste(conn, int(ident))
        return {
            "entry": entry,
            "duplicate": None,
            "warnings": self._warnings("taste", {"rule": entry["rule"]}),
        }

    def delete_taste(self, ident: int) -> dict:
        """Forget one taste for good — the user's own `rh taste delete`."""
        with self._connect() as conn:
            entry = self._get_taste(conn, int(ident))
            conn.execute("DELETE FROM tastes WHERE id=?", (int(ident),))
        return entry

    # -- writes --------------------------------------------------------------

    def add_entry(
        self,
        kind: str,
        topic: str,
        title: str,
        detail: str,
        *,
        fix: str = "",
        tags: list[str] | None = None,
        origin: str = "",
        link_id: int | None = None,
    ) -> dict:
        """Insert a mistake|learning|instruction; `link_id` joins mistake↔learning."""
        if kind not in ENTRY_KINDS:
            raise ValueError(f"kind must be one of {ENTRY_KINDS} (map uses add_map)")
        topic = slugify_topic(topic)
        if not topic:
            raise ValueError("--topic is required (a domain slug, e.g. photonics)")
        if not str(title).strip():
            raise ValueError("a title is required — one short line")
        if not str(detail).strip():
            raise ValueError(
                "detail (-m) is required — what happened / the instruction"
            )
        now = now_iso()
        with self._connect() as conn:
            dup = self._duplicate(conn, kind, topic, title)
            if link_id is not None:
                other = "learning" if kind == "mistake" else "mistake"
                if kind == "instruction":
                    raise ValueError(
                        "instructions do not link — link mistakes and learnings"
                    )
                self._get_row(conn, other, int(link_id))  # must exist
            cur = conn.execute(
                f"INSERT INTO {TABLES[kind]} (topic,title,detail,fix,tags,origin,created_at,updated_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (
                    topic,
                    title.strip(),
                    detail.strip(),
                    fix.strip(),
                    ",".join(_norm_tags(tags)),
                    origin.strip(),
                    now,
                    now,
                ),
            )
            entry = self._get_row(conn, kind, cur.lastrowid)
            if link_id is not None:
                pair = (
                    (entry["id"], int(link_id))
                    if kind == "mistake"
                    else (int(link_id), entry["id"])
                )
                conn.execute("INSERT OR IGNORE INTO links VALUES (?,?)", pair)
        return {
            "entry": entry,
            "duplicate": dup,
            "warnings": self._warnings(kind, entry),
        }

    def add_map(
        self,
        topic: str,
        problem: str,
        *,
        approach: str = "",
        steps: list[str] | None = None,
        variations: list[dict] | None = None,
        tags: list[str] | None = None,
        origin: str = "",
    ) -> dict:
        """One row per approach to `problem`; empty steps = open (unsolved yet)."""
        topic = slugify_topic(topic)
        if not topic:
            raise ValueError("--topic is required (a domain slug, e.g. photonics)")
        if not str(problem).strip():
            raise ValueError("--problem is required — the clean problem statement")
        clean_vars = []
        for v in variations or []:
            if (
                not str(v.get("when") or "").strip()
                or not str(v.get("then") or "").strip()
            ):
                raise ValueError("each variation needs both --when and --then")
            clean_vars.append({"when": v["when"].strip(), "then": v["then"].strip()})
        now = now_iso()
        with self._connect() as conn:
            dup = self._duplicate(conn, "map", topic, problem)
            cur = conn.execute(
                "INSERT INTO map (topic,problem,approach,steps,variations,tags,origin,created_at,updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    topic,
                    problem.strip(),
                    approach.strip(),
                    json.dumps([s.strip() for s in (steps or []) if str(s).strip()]),
                    json.dumps(clean_vars),
                    ",".join(_norm_tags(tags)),
                    origin.strip(),
                    now,
                    now,
                ),
            )
            entry = self._get_row(conn, "map", cur.lastrowid)
        return {
            "entry": entry,
            "duplicate": dup,
            "warnings": self._warnings("map", entry),
        }

    def edit(self, kind: str, ident: int, **fields) -> dict:
        """Correct an entry in place (agents' own recording mistakes included).

        Allowed: title/detail/fix (entries), problem/approach (map), plus
        topic/tags/origin on any kind. `tags` replaces when given. Steps and
        variations grow via add_step/add_variation, never by replacement here.
        """
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        allowed = {"topic", "tags", "origin"} | (
            {"problem", "approach"} if kind == "map" else {"title", "detail", "fix"}
        )
        if kind == "instruction":
            allowed.discard("fix")
        bad = set(fields) - allowed
        if bad:
            raise ValueError(f"cannot edit {kind} field(s): {', '.join(sorted(bad))}")
        updates = {k: v for k, v in fields.items() if v is not None}
        if not updates:
            raise ValueError(
                "nothing to edit — pass --title/--detail/--fix/--topic/--tag/--from"
            )
        if "topic" in updates:
            updates["topic"] = slugify_topic(updates["topic"])
            if not updates["topic"]:
                raise ValueError("--topic must not be empty")
        if "tags" in updates:
            updates["tags"] = ",".join(_norm_tags(updates.pop("tags")))
        for k in list(updates):
            if k not in ("topic", "tags"):
                updates[k] = str(updates[k]).strip()
        with self._connect() as conn:
            self._get_row(conn, kind, int(ident))
            sets = ", ".join(f"{k}=?" for k in updates) + ", updated_at=?"
            conn.execute(
                f"UPDATE {TABLES[kind]} SET {sets} WHERE id=?",
                (*updates.values(), now_iso(), int(ident)),
            )
            entry = self._get_row(conn, kind, int(ident))
        return {
            "entry": entry,
            "duplicate": None,
            "warnings": self._warnings(kind, entry),
        }

    def add_step(self, map_id: int, step: str) -> dict:
        if not str(step).strip():
            raise ValueError("--step must not be empty")
        with self._connect() as conn:
            entry = self._get_row(conn, "map", int(map_id))
            steps = entry["steps"] + [step.strip()]
            conn.execute(
                "UPDATE map SET steps=?, updated_at=? WHERE id=?",
                (json.dumps(steps), now_iso(), int(map_id)),
            )
            return self._get_row(conn, "map", int(map_id))

    def add_variation(self, map_id: int, when: str, then: str) -> dict:
        if not str(when).strip() or not str(then).strip():
            raise ValueError("a variation needs both --when and --then")
        with self._connect() as conn:
            entry = self._get_row(conn, "map", int(map_id))
            variations = entry["variations"] + [
                {"when": when.strip(), "then": then.strip()}
            ]
            conn.execute(
                "UPDATE map SET variations=?, updated_at=? WHERE id=?",
                (json.dumps(variations), now_iso(), int(map_id)),
            )
            return self._get_row(conn, "map", int(map_id))

    def set_steps(self, map_id: int, steps: list[str]) -> dict:
        """Replace a map's steps — the user's edit form, not an agent path.

        Agents append with `add_step`; the local web UI shows the steps as one
        list and must be able to shorten it, so replacement lives here.
        """
        clean = [str(s).strip() for s in steps if str(s).strip()]
        with self._connect() as conn:
            self._get_row(conn, "map", int(map_id))
            conn.execute(
                "UPDATE map SET steps=?, updated_at=? WHERE id=?",
                (json.dumps(clean), now_iso(), int(map_id)),
            )
            return self._get_row(conn, "map", int(map_id))

    def set_variations(self, map_id: int, variations: list[dict]) -> dict:
        """Replace a map's `{when, then}` variations (same web-UI surface)."""
        clean = []
        for v in variations:
            if (
                not str(v.get("when") or "").strip()
                or not str(v.get("then") or "").strip()
            ):
                raise ValueError("each variation needs both a condition and a path")
            clean.append(
                {"when": str(v["when"]).strip(), "then": str(v["then"]).strip()}
            )
        with self._connect() as conn:
            self._get_row(conn, "map", int(map_id))
            conn.execute(
                "UPDATE map SET variations=?, updated_at=? WHERE id=?",
                (json.dumps(clean), now_iso(), int(map_id)),
            )
            return self._get_row(conn, "map", int(map_id))

    def retire(
        self, kind: str, ident: int, reason: str, superseded_by: str = ""
    ) -> dict:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        if not str(reason).strip():
            raise ValueError("retire needs --reason: say why, so the record keeps it")
        target = ""
        if superseded_by:
            target_kind, sep, target_id = str(superseded_by).partition(":")
            if not sep or target_kind not in KINDS or not target_id.isdigit():
                raise ValueError("--superseded-by must look like mistake:4 (kind:id)")
            target = f"{target_kind}:{int(target_id)}"
        with self._connect() as conn:
            entry = self._get_row(conn, kind, int(ident))
            if target:
                self._get_row(conn, target_kind, int(target_id))
            if entry["state"] == "retired":
                raise ValueError(
                    f"{kind} #{ident} is already retired ({entry['retire_reason']})"
                )
            conn.execute(
                f"UPDATE {TABLES[kind]} SET state='retired', retire_reason=?,"
                " superseded_by=?, updated_at=? WHERE id=?",
                (reason.strip(), target, now_iso(), int(ident)),
            )
            return self._get_row(conn, kind, int(ident))

    def delete(self, kind: str, ident: int) -> dict:
        """Remove one entry for good — the user's own web UI, never an agent path.

        Agents have no delete (rule 20): they `edit` a wrong entry or `retire` a
        superseded one. The local web UI is the user's surface, so deletion lives
        there and only there.
        """
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        with self._connect() as conn:
            entry = self._get_row(conn, kind, int(ident))
            if kind == "mistake":
                conn.execute("DELETE FROM links WHERE mistake_id=?", (int(ident),))
            elif kind == "learning":
                conn.execute("DELETE FROM links WHERE learning_id=?", (int(ident),))
            conn.execute(f"DELETE FROM {TABLES[kind]} WHERE id=?", (int(ident),))
        return entry

    # -- reads ---------------------------------------------------------------

    def show(self, kind: str, ident: int) -> dict:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        with self._connect() as conn:
            entry = self._get_row(conn, kind, int(ident))
            links: dict[str, list[dict]] = {}
            if kind == "mistake":
                links["learnings"] = [
                    self._row("learning", r)
                    for r in conn.execute(
                        "SELECT l.* FROM learnings l JOIN links k ON k.learning_id=l.id"
                        " WHERE k.mistake_id=? ORDER BY l.id",
                        (entry["id"],),
                    )
                ]
            elif kind == "learning":
                links["mistakes"] = [
                    self._row("mistake", r)
                    for r in conn.execute(
                        "SELECT m.* FROM mistakes m JOIN links k ON k.mistake_id=m.id"
                        " WHERE k.learning_id=? ORDER BY m.id",
                        (entry["id"],),
                    )
                ]
            if entry.get("superseded_by"):
                skind, _, sid = entry["superseded_by"].partition(":")
                try:
                    links["superseded_by"] = [self._get_row(conn, skind, int(sid))]
                except (KeyError, ValueError):
                    pass
            return {"entry": entry, "links": links}

    def list_entries(
        self,
        kind: str,
        *,
        topic: str = "",
        include_retired: bool = False,
        open_only: bool = False,
    ) -> list[dict]:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        sql = f"SELECT * FROM {TABLES[kind]} WHERE 1=1"
        params: list = []
        if topic:
            sql += " AND topic=?"
            params.append(slugify_topic(topic))
        if not include_retired:
            sql += " AND state='active'"
        sql += " ORDER BY id"
        with self._connect() as conn:
            rows = [self._row(kind, r) for r in conn.execute(sql, params)]
        if kind == "map" and open_only:
            rows = [r for r in rows if r["open"]]
        return rows

    def topics(self) -> list[dict]:
        with self._connect() as conn:
            found: dict[str, dict] = {}

            def ensure(topic):
                return found.setdefault(
                    topic,
                    {
                        "topic": topic,
                        "mistakes": 0,
                        "learnings": 0,
                        "instructions": 0,
                        "map": 0,
                        "open_map": 0,
                    },
                )

            for kind in ENTRY_KINDS:
                plural = TABLES[kind]
                for row in conn.execute(
                    f"SELECT topic, COUNT(*) c FROM {plural} WHERE state='active' GROUP BY topic"
                ):
                    ensure(row["topic"])[plural] = row["c"]
                for row in conn.execute(f"SELECT DISTINCT topic FROM {plural}"):
                    ensure(row["topic"])
            for row in conn.execute(
                "SELECT topic, COUNT(*) c FROM map WHERE state='active' GROUP BY topic"
            ):
                ensure(row["topic"])["map"] = row["c"]
            for row in conn.execute("SELECT DISTINCT topic FROM map"):
                ensure(row["topic"])
            for row in conn.execute(
                "SELECT topic, COUNT(*) c FROM map WHERE state='active' AND steps='[]' GROUP BY topic"
            ):
                ensure(row["topic"])["open_map"] = row["c"]
        return [found[t] for t in sorted(found)]

    _SEARCH_COLS = {
        "mistake": ("title", "detail", "fix", "tags", "topic"),
        "learning": ("title", "detail", "fix", "tags", "topic"),
        "instruction": ("title", "detail", "fix", "tags", "topic"),
        "map": ("problem", "approach", "steps", "variations", "tags", "topic"),
    }

    def search(self, query: str, *, topic: str = "", kind: str = "") -> list[dict]:
        if not str(query).strip():
            raise ValueError("search needs a query")
        kinds = [kind] if kind else list(KINDS)
        for k in kinds:
            if k not in KINDS:
                raise ValueError(f"kind must be one of {KINDS}")
        pattern = "%" + re.sub(r"([%_\\])", r"\\\1", query.strip()) + "%"
        out: list[dict] = []
        with self._connect() as conn:
            for k in kinds:
                cols = " OR ".join(
                    f"{c} LIKE ? ESCAPE '\\'" for c in self._SEARCH_COLS[k]
                )
                sql = f"SELECT * FROM {TABLES[k]} WHERE state='active' AND ({cols})"
                params: list = [pattern] * len(self._SEARCH_COLS[k])
                if topic:
                    sql += " AND topic=?"
                    params.append(slugify_topic(topic))
                sql += " ORDER BY id"
                out.extend(self._row(k, r) for r in conn.execute(sql, params))
        return out
