"""SQLite storage. Every message is a row that points at the one before it, so a talk is a path
through a tree, and splitting it at any point just means adding another child."""

import json
import sqlite3
import uuid
from pathlib import Path

from .models import NewRun, Playbook, Secret

HUMAN = -1  # `round` for messages typed by a person and the replies to them
EXAM, EXAM_WITH_PLAYBOOK = -2, -3  # `round` for scorecard talks

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, situation TEXT NOT NULL, rounds INT NOT NULL, budget REAL NOT NULL,
  spent REAL NOT NULL DEFAULT 0, demo INT NOT NULL, status TEXT NOT NULL DEFAULT 'running',
  error TEXT, playbook TEXT, checked INT NOT NULL DEFAULT 0,
  created TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS people (
  run TEXT NOT NULL, idx INT NOT NULL, secret TEXT NOT NULL, lim REAL, PRIMARY KEY (run, idx));
CREATE TABLE IF NOT EXISTS nodes (
  id INTEGER PRIMARY KEY, run TEXT NOT NULL, person INT NOT NULL, parent INT,
  speaker TEXT NOT NULL CHECK (speaker IN ('you', 'them')), say TEXT NOT NULL,
  tactic TEXT NOT NULL DEFAULT '', offer REAL, round INT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open', value REAL, score REAL, note TEXT,
  before REAL, reviewed INT NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS nodes_run ON nodes (run);
CREATE INDEX IF NOT EXISTS nodes_parent ON nodes (parent);
"""


class Store:
    # ponytail: one shared connection, called straight from the event loop. Fine for one person on
    # one machine; move to aiosqlite if this ever serves many people.
    def __init__(self, path: str | Path):
        self.db = sqlite3.connect(path, isolation_level=None, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        if "feedback" not in {c["name"] for c in self._rows("PRAGMA table_info(nodes)")}:  # files made by an earlier version
            self.db.execute("ALTER TABLE nodes ADD COLUMN feedback TEXT")

    def _rows(self, sql: str, *args) -> list[dict]:
        return [dict(r) for r in self.db.execute(sql, args)]

    # runs
    def new_run(self, new: NewRun, demo: bool) -> str:
        run = uuid.uuid4().hex[:12]
        self.db.execute(
            "INSERT INTO runs (id, situation, rounds, budget, demo) VALUES (?,?,?,?,?)",
            (run, new.model_dump_json(exclude={"rounds", "budget"}), new.rounds, new.budget, demo),
        )
        return run

    def run(self, run: str) -> dict | None:
        rows = self._rows("SELECT * FROM runs WHERE id=?", run)
        if not rows:
            return None
        row = rows[0]
        row["situation"] = json.loads(row["situation"])
        row["playbook"] = json.loads(row["playbook"]) if row["playbook"] else None
        return row

    def runs(self) -> list[dict]:
        rows = self._rows(
            "SELECT id, situation, status, demo, created FROM runs ORDER BY created DESC, rowid DESC LIMIT 50"
        )
        return [{"goal": json.loads(r.pop("situation"))["goal"], **r} for r in rows]

    def running(self) -> list[str]:
        return [r["id"] for r in self._rows("SELECT id FROM runs WHERE status='running'")]

    def set_status(self, run: str, status: str, error: str | None = None):
        self.db.execute("UPDATE runs SET status=?, error=? WHERE id=?", (status, error, run))

    def delete_run(self, run: str):
        with self.transaction():
            for table, column in (("nodes", "run"), ("people", "run"), ("runs", "id")):
                self.db.execute(f"DELETE FROM {table} WHERE {column}=?", (run,))

    def save_playbook(self, run: str, playbook: Playbook, checked: bool):
        self.db.execute(
            "UPDATE runs SET playbook=?, checked=? WHERE id=?", (playbook.model_dump_json(), checked, run)
        )

    def spend(self, run: str, dollars: float):
        self.db.execute("UPDATE runs SET spent = spent + ? WHERE id=?", (dollars, run))

    def raise_budget(self, run: str, dollars: float):
        self.db.execute("UPDATE runs SET budget = budget + ? WHERE id=?", (dollars, run))

    # people
    def add_people(self, run: str, secrets: list[Secret], limits: list[float | None], start: int = 0):
        rows = [
            (run, i, s.model_dump_json(), lim)
            for i, (s, lim) in enumerate(zip(secrets, limits, strict=True), start)
        ]
        with self.transaction():
            self.db.executemany("INSERT INTO people VALUES (?,?,?,?)", rows)

    def people(self, run: str) -> list[dict]:
        rows = self._rows("SELECT * FROM people WHERE run=? ORDER BY idx", run)
        return [{**r, "secret": json.loads(r["secret"])} for r in rows]

    # nodes
    def add(self, run: str, person: int, parent: int | None, speaker: str, say: str, **cols) -> int:
        cols = {"run": run, "person": person, "parent": parent, "speaker": speaker, "say": say, "round": 0, **cols}
        names, marks = ", ".join(cols), ", ".join("?" * len(cols))
        return self.db.execute(f"INSERT INTO nodes ({names}) VALUES ({marks})", tuple(cols.values())).lastrowid

    def update(self, node: int, **cols):
        sets = ", ".join(f"{c}=?" for c in cols)
        self.db.execute(f"UPDATE nodes SET {sets} WHERE id=?", (*cols.values(), node))

    def node(self, node: int) -> dict | None:
        return next(iter(self._rows("SELECT * FROM nodes WHERE id=?", node)), None)

    def nodes(self, run: str) -> list[dict]:
        return self._rows("SELECT * FROM nodes WHERE run=? ORDER BY id", run)

    def path(self, node: int) -> list[dict]:
        return self._rows(
            """WITH RECURSIVE up(id, parent, depth) AS (
                 SELECT id, parent, 0 FROM nodes WHERE id=?
                 UNION ALL SELECT n.id, n.parent, up.depth + 1 FROM nodes n JOIN up ON n.id = up.parent)
               SELECT nodes.* FROM up JOIN nodes USING (id) ORDER BY up.depth DESC""",
            node,
        )

    def unfinished(self, run: str) -> list[int]:
        """Rehearsal talks that still need playing out."""
        rows = self._rows(
            """SELECT id FROM nodes n WHERE run=? AND status='open' AND round >= 0
               AND NOT EXISTS (SELECT 1 FROM nodes c WHERE c.parent = n.id AND c.round >= 0)""",
            run,
        )
        return [r["id"] for r in rows]

    def reopen(self, run: str):
        """Give rehearsal talks that were cut short another go."""
        self.db.execute("""UPDATE nodes SET status='open', note=NULL
                           WHERE run=? AND round >= 0 AND status IN ('stopped', 'error', 'void')""", (run,))

    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        return self.db  # sqlite3's own context manager commits, or rolls back on error
