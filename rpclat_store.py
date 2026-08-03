"""SQLite storage for probe runs."""

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    endpoint TEXT NOT NULL,
    url TEXT NOT NULL,
    samples INTEGER NOT NULL,
    successes INTEGER NOT NULL,
    median_ms REAL,
    block INTEGER,
    recorded_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def connect(path):
    """Open the history database, creating parent directories as needed."""
    target = str(path)
    if target != ":memory:":
        Path(target).expanduser().parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target)
    conn.row_factory = sqlite3.Row
    conn.execute(SCHEMA)
    conn.commit()
    return conn


def save_run(conn, row):
    """Append one summary row for a single endpoint."""
    conn.execute(
        "INSERT INTO runs (endpoint, url, samples, successes, median_ms, block)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (
            row["endpoint"],
            row["url"],
            row["samples"],
            row["successes"],
            row["median_ms"],
            row["block"],
        ),
    )
    conn.commit()


def recent_runs(conn, limit=10):
    """Return the newest stored rows, most recent first."""
    cursor = conn.execute(
        "SELECT endpoint, samples, successes, median_ms, block, recorded_at"
        " FROM runs ORDER BY id DESC LIMIT ?",
        (int(limit),),
    )
    return cursor.fetchall()
