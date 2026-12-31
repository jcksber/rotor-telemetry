from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import json

import pyarrow.parquet as pq

from rotor import history
from rotor.pipeline import Pipeline
from rotor.simulator import sample


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "run.sqlite3"
        self.open()

    def open(self):
        self.p = Pipeline(self.path, seed=42)
        self.addCleanup(self.p.db.close)
        self.db = self.p.db

    def flush(self):
        return history.flush(self.db, self.p.archive)

    def table(self, name):
        return pq.read_table(self.p.archive / name)

    def test_restart_partial_publish_late_arrival_and_replay(self):
        self.p.ingest(2, [sample(1, 2), sample(2, 2)])
        original = history.publish

        def crash(pq, base, dataset, *args):
            if dataset == "readings":
                raise OSError("interrupted")
            return original(pq, base, dataset, *args)

        with patch.object(history, "publish", side_effect=crash):
            with self.assertRaises(OSError):
                self.flush()
        self.assertEqual(history.progress(self.db)[0], 0)
        self.db.close()
        self.open()
        self.p.ingest(3, [sample(1, 1), sample(2, 3), dict(sample(3, 3), temperature=-999)])
        self.p.replay()
        self.assertTrue(self.flush())
        self.assertTrue(self.flush())
        self.assertFalse(self.flush())
        readings = self.table("readings")
        self.assertEqual(readings.num_rows, 4)
        self.assertEqual(self.table("batches").num_rows, 3)
        self.assertEqual(self.table("exceptions").num_rows, 5)
        late = next(row for row in readings.to_pylist() if row["tick"] == 1)
        self.assertEqual(late["received_tick"], 3)
        self.assertEqual(late["batch_id"], 2)
        self.assertEqual(late["model_version"], 4)
        self.assertIsNotNone(late["received_at"].tzinfo)
        self.assertEqual(len(set(readings["run_id"].to_pylist())), 1)
        self.assertEqual(history.verify(self.db, self.p.archive), 5)
        self.assertEqual(history.summary(self.p)["rows"], 4)

    def test_only_archived_rows_expire(self):
        for t in [1, 30]:
            self.p.ingest(t, [sample(1, t)] * 2)
        self.flush()
        for t in [31, 32, 660]:
            self.p.ingest(t, [sample(1, t)] * 2)
        self.assertEqual(self.db.execute("SELECT min(tick) FROM readings").fetchone()[0], 31)
        self.flush()
        for name in ("batches", "readings", "exceptions"):
            self.assertEqual(self.table(name).num_rows, 5)
        self.assertEqual(self.table("readings")["tick"].to_pylist(), [1, 30, 31, 32, 660])

    def test_file_conflict_never_overwrites_or_advances(self):
        self.p.advance()
        with patch.object(history, "digest", side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):
                self.flush()
        first = next(self.db.execute("SELECT first_batch FROM publications"))[0]
        path = self.p.archive / "batches" / f"{self.p.run['run_id']}-{first:012}-{first:012}.parquet"
        path.write_bytes(b"keep")
        with self.assertRaisesRegex(IOError, "conflict"):
            self.flush()
        self.assertEqual(path.read_bytes(), b"keep")
        self.assertEqual(history.progress(self.db)[0], 0)

    def test_fault_labels_separate_and_typed(self):
        self.p.control(42, True)
        self.p.advance()
        self.flush()
        self.p.control(42, False)
        self.p.advance()
        self.flush()
        self.assertEqual(self.table("labels")["phase"].to_pylist(), ["start", "repair"])
        self.assertEqual(self.table("events").num_rows, 2)
        data = self.table("readings")
        self.assertTrue(
            set(data.column_names).isdisjoint({"severity", "phase", "start", "cause", "due"})
        )
        self.assertEqual(data["cpu_pct"].null_count, 400)
        self.assertEqual(data["rpm"].null_count, 600)

    def test_v2_migration_preserves_delivery_and_unknown_wall_clock(self):
        other = self.path.parent / "legacy.sqlite3"
        db = sqlite3.connect(other)
        db.executescript(Path("rotor/schema.sql").read_text())
        db.execute("PRAGMA user_version=2")
        row = sample(1, 405)
        db.execute("INSERT INTO batches VALUES (412,406,?,1,0,0,0)", (json.dumps([row]),))
        db.execute(
            """INSERT INTO readings(asset,tick,equipment,temperature,power,vibration,rpm,torque)
                      VALUES (:asset,:tick,:equipment,:temperature,:power,:vibration,:rpm,:torque)""",
            row,
        )
        db.execute("INSERT INTO faults VALUES (1,403,NULL)")
        db.execute("INSERT INTO automation VALUES (1,1)")
        db.execute("INSERT INTO fault_schedule VALUES(0,1,490)")
        db.commit()
        db.close()
        p = Pipeline(other)
        self.addCleanup(p.db.close)
        self.assertEqual(p.incidents.load()[1].due, 490)
        self.assertEqual(p.db.execute("SELECT count(*) FROM fault_schedule").fetchone()[0], 1)
        history.flush(p.db, p.archive)
        old = self.table("readings").to_pylist()[0]
        self.assertEqual(
            (
                old["batch_id"],
                old["tick"],
                old["received_tick"],
                old["received_at"],
                old["model_version"],
            ),
            (412, 405, 406, None, 2),
        )
