from __future__ import annotations

import csv
import datetime as dt
import sqlite3
from pathlib import Path

DRY_RUN_TAG = "[dry run] "
FINAL_STATUSES = ("applied", "already_applied", "skipped", "needs_review", "manual_required")


class JobDB:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, timeout=10, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS jobs (
                key TEXT PRIMARY KEY,
                platform TEXT,
                title TEXT,
                company TEXT,
                location TEXT,
                url TEXT,
                apply_type TEXT,
                external_url TEXT,
                status TEXT,
                reason TEXT,
                updated_at TEXT
            )"""
        )
        self.conn.commit()

    def seen(self, key: str) -> bool:
        row = self.conn.execute("SELECT status, reason FROM jobs WHERE key=?", (key,)).fetchone()
        if not row or row["status"] not in FINAL_STATUSES:
            return False
        # A dry run only looked at the job; a real run should still apply.
        return not (row["reason"] or "").startswith(DRY_RUN_TAG)

    def record(self, key: str, platform: str, status: str, reason: str = "", **fields) -> None:
        now = dt.datetime.now().isoformat(timespec="seconds")
        cols = {"platform": platform, "status": status, "reason": reason[:500], "updated_at": now, **fields}
        existing = self.conn.execute("SELECT 1 FROM jobs WHERE key=?", (key,)).fetchone()
        if existing:
            sets = ", ".join(f"{c}=?" for c in cols)
            self.conn.execute(f"UPDATE jobs SET {sets} WHERE key=?", (*cols.values(), key))
        else:
            names = ", ".join(["key", *cols])
            marks = ", ".join("?" for _ in range(len(cols) + 1))
            self.conn.execute(f"INSERT INTO jobs ({names}) VALUES ({marks})", (key, *cols.values()))
        self.conn.commit()

    def applied_today(self, platform: str) -> int:
        today = dt.date.today().isoformat()
        row = self.conn.execute(
            "SELECT COUNT(*) AS n FROM jobs WHERE platform=? AND status='applied' AND updated_at LIKE ?",
            (platform, f"{today}%"),
        ).fetchone()
        return row["n"]

    def by_status(self, *statuses: str) -> list[sqlite3.Row]:
        marks = ",".join("?" for _ in statuses)
        return self.conn.execute(
            f"SELECT * FROM jobs WHERE status IN ({marks}) ORDER BY updated_at", statuses
        ).fetchall()

    def summary(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT platform, status, COUNT(*) AS n FROM jobs GROUP BY platform, status ORDER BY platform, status"
        ).fetchall()

    def export_csv(self, path: Path) -> int:
        rows = self.conn.execute("SELECT * FROM jobs ORDER BY updated_at DESC").fetchall()
        with open(path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            if rows:
                writer.writerow(rows[0].keys())
            for r in rows:
                writer.writerow(list(r))
        return len(rows)
