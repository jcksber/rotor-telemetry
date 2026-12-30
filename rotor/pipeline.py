"""Crash-recoverable, single-writer telemetry pipeline backed by SQLite."""

import json
import math
from pathlib import Path
import random
import sqlite3
import time

from . import history
from .incidents import Incidents

from . import simulator as sim

PERSISTENCE = 3
KEEP_TICKS = 600
RULES = {
    "robot": {"field": "vibration", "warning": 4.5, "critical": 7.1},
    "rack": {"field": "temperature", "warning": 30, "critical": 37},
}
RANGES = {
    "robot": dict(
        temperature=(-40, 200), power=(0, 100), vibration=(0, 100), rpm=(0, 3600), torque=(0, 100)
    ),
    "rack": dict(
        temperature=(-40, 100),
        power=(0, 100),
        cpu_pct=(0, 100),
        fan_rpm=(0, 30000),
        exhaust_c=(-40, 150),
    ),
}
INSERT = {
    kind: f"INSERT INTO readings(asset,tick,equipment,batch_id,{','.join(fields)}) "
    f"VALUES (:asset,:tick,:equipment,:batch_id,:{',:'.join(fields)}) "
    "ON CONFLICT(asset,tick) DO NOTHING"
    for kind, fields in RANGES.items()
}


def validate(row, now):
    if not isinstance(row, dict) or type(row.get("v")) is not int or row["v"] != 2:
        return "Unknown schema version"
    if type(row.get("asset")) is not int or not 1 <= row["asset"] <= sim.ASSETS:
        return "Unknown asset"
    if type(row.get("tick")) is not int or not max(1, now - KEEP_TICKS + 1) <= row["tick"] <= now:
        return "Event time outside retention window"
    kind = sim.equipment(row["asset"])
    if row.get("equipment") != kind:
        return "Equipment does not match site"
    if len(row) != 4 + len(RANGES[kind]):
        return "Unexpected sensor fields"
    for field, (low, high) in RANGES[kind].items():
        value = row.get(field)
        if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
            return f"Invalid {field}"
        if field in ("rpm", "fan_rpm") and type(value) is not int:
            return f"Invalid {field}"


def detect(row, last):
    """Require three consecutive observations for entry and confirmed recovery."""
    asset, tick = row["asset"], row["tick"]
    prev, warning, critical, status, clear = last
    if prev != tick - 1:
        warning = critical = clear = 0
    rule = RULES[row["equipment"]]
    value = row[rule["field"]]
    warning = warning + 1 if value >= rule["warning"] else 0
    critical = critical + 1 if value >= rule["critical"] else 0
    clear = clear + 1 if value < rule["warning"] - 0.3 else 0
    if row["power"] == 0 or row.get("rpm") == 0:
        status, clear = "stopped", 0
    elif critical >= PERSISTENCE:
        status = "critical"
    elif clear >= PERSISTENCE:
        status = "healthy"
    elif warning >= PERSISTENCE and status != "critical":
        status = "warning"
    elif status == "stopped":
        status = "recovering"
    return asset, tick, warning, critical, status, clear


class Pipeline:
    def __init__(self, path=":memory:", *, rng=None, seed=None):
        self.path = None if str(path) == ":memory:" else Path(path).resolve()
        self.archive = self.path.parent / "history" if self.path else None
        self.db = sqlite3.connect(path, check_same_thread=False)
        if self.db.execute("PRAGMA table_info(readings)").fetchone() and self.db.execute(
            "PRAGMA user_version"
        ).fetchone()[0] not in (2, 3):
            self.db.close()
            raise ValueError("Incompatible telemetry database. Use a new --database path.")
        self.db.row_factory = sqlite3.Row
        self.db.executescript(Path(__file__).with_name("schema.sql").read_text())
        if seed is None:
            seed = (rng or random.SystemRandom()).getrandbits(46)
        self.run = history.migrate(self.db, seed)
        self.incidents = Incidents(self.db, self.run["seed"])
        self.recover()

    @property
    def tick(self):
        return self.db.execute("SELECT COALESCE(MAX(tick), 0) FROM batches").fetchone()[0]

    def active(self, tick):
        return dict(
            self.db.execute(
                "SELECT asset, start FROM faults WHERE start <= ? AND (end IS NULL OR end > ?)",
                (tick, tick),
            )
        )

    @property
    def random_enabled(self):
        return self.incidents.enabled

    def start_live(self):
        if not self.db.execute("SELECT 1 FROM automation WHERE id=1").fetchone():
            self.set_random(True)

    def set_random(self, enabled):
        self.incidents.switch(enabled, self.tick)

    def control(self, asset, inject):
        if type(asset) is not int or not 1 <= asset <= sim.ASSETS:
            raise ValueError("Unknown asset")
        with self.db:
            self.incidents.manual(asset, inject, self.tick + 1)

    def event(self, tick, asset, kind, message):
        self.db.execute(
            "INSERT INTO events(tick,asset,kind,message) VALUES (?,?,?,?)", (tick, asset, kind, message)
        )

    def advance(self):
        tick = self.tick + 1
        # Commit the scheduled controls and their raw batch together. A restart can
        # then consume the pending batch without drawing another random incident.
        with self.db:
            rows = self.incidents.generate(tick, self.run["epoch_us"] // 1_000_000)
            self._append_batch(tick, rows)
        self.recover()

    def _append_batch(self, tick, rows):
        return self.db.execute(
            "INSERT INTO batches(tick,received_us,payload) VALUES (?,?,?)",
            (tick, time.time_ns() // 1000, json.dumps(rows, separators=(",", ":"))),
        ).lastrowid

    def stage(self, tick, rows):
        with self.db:
            return self._append_batch(tick, rows)

    def ingest(self, tick, rows):
        self.stage(tick, rows)
        self.recover()

    def replay(self):
        latest = self.db.execute("SELECT tick,payload FROM batches ORDER BY id DESC LIMIT 1").fetchone()
        if latest:
            self.ingest(latest["tick"], json.loads(latest["payload"]))

    def recover(self):
        pending = self.db.execute("SELECT * FROM batches WHERE on_time IS NULL ORDER BY id").fetchall()
        for batch in pending:
            with self.db:
                self._consume(batch)

    def _consume(self, batch):
        bid, now = batch["id"], batch["tick"]
        states = {r[0]: tuple(r)[1:] for r in self.db.execute("SELECT * FROM current")}
        changes, issues = {}, []
        on_time = late = invalid = duplicates = 0
        for row in json.loads(batch["payload"]):
            error = validate(row, now)
            if error:
                invalid += 1
                issues.append((bid, "invalid", error, json.dumps(row)))
                continue
            asset, tick = row["asset"], row["tick"]
            inserted = self.db.execute(INSERT[row["equipment"]], dict(row, batch_id=bid))
            if not inserted.rowcount:
                duplicates += 1
                issues.append((bid, "duplicate", "Repeated asset and timestamp", json.dumps(row)))
                continue
            last = states.get(asset, (0, 0, 0, "healthy", 0))
            if tick <= last[0]:
                late += 1
                issues.append((bid, "late", "Saved to history only", json.dumps(row)))
                continue
            on_time += 1
            change = detect(row, last)
            states[asset] = change[1:]
            changes[asset] = change
            if change[4] != last[3]:
                if row["equipment"] == "rack":
                    detail = f'{row["temperature"]:.1f} °C inlet · {row["fan_rpm"]:,} fan rpm'
                else:
                    detail = f'{row["vibration"]:.2f} mm/s RMS · {row["rpm"]:,} rpm'
                self.event(tick, asset, change[4], detail)
        self.db.executemany("INSERT OR REPLACE INTO current VALUES (?,?,?,?,?,?)", changes.values())
        self.db.executemany("INSERT INTO exceptions VALUES (?,?,?,?)", issues)
        self.db.execute(
            "UPDATE batches SET on_time=?, late=?, duplicates=?, invalid=? WHERE id=?",
            (on_time, late, duplicates, invalid, bid),
        )
        if now > KEEP_TICKS and now % 30 == 0:
            # Only expire the dashboard cache after verified publication. If an
            # archive write fails, all source data remains in the SQLite spool.
            high = history.progress(self.db)[0]
            if high:
                cutoff = now - KEEP_TICKS
                self.db.execute(
                    "DELETE FROM readings WHERE tick<=? AND (batch_id<=? OR batch_id IS NULL)",
                    (cutoff, high),
                )
                self.db.execute(
                    """DELETE FROM exceptions WHERE batch IN
                                (SELECT id FROM batches WHERE tick<=? AND id<=?)""",
                    (cutoff, high),
                )
                self.db.execute("DELETE FROM batches WHERE tick<=? AND id<=?", (cutoff, high))
