import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from rotor.pipeline import Pipeline, validate
from rotor.server import dashboard
from rotor.simulator import ASSETS, sample


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.pipeline = Pipeline(seed=42)
        self.db = self.pipeline.db
        self.addCleanup(self.db.close)

    def rows(self, query):
        return list(map(tuple, self.db.execute(query)))

    def test_contract(self):
        row = sample(1, 1)
        self.assertIsNone(validate(row, 1))
        for bad in [
            None,
            {},
            dict(row, rpm=1.5),
            dict(row, tick=True),
            dict(row, v=1),
            dict(row, asset=501),
            dict(row, torque=-1),
            dict(row, vibration=float("nan")),
            dict(row, temperature=float("inf")),
            dict(row, power=False),
            dict(row, tick=2),
        ]:
            with self.subTest(packet=bad):
                self.assertIsNotNone(validate(bad, 1))
        self.assertIsNotNone(validate(row, 601))

    def test_duplicate_and_invalid_are_independent(self):
        row = sample(1, 1)
        self.pipeline.ingest(1, [dict(row, torque=-1), row, dict(row, rpm=0)])
        self.assertEqual(self.rows("SELECT on_time,duplicates,invalid FROM batches"), [(1, 1, 1)])
        self.assertEqual(self.rows("SELECT rpm FROM readings"), [(row["rpm"],)])
        self.assertEqual(self.rows("SELECT status FROM current"), [("healthy",)])
        payload = self.rows("SELECT payload FROM exceptions WHERE reason='invalid'")[0][0]
        self.assertEqual(json.loads(payload)["torque"], -1)

    def test_out_of_order_history_does_not_rewind_live_state(self):
        self.pipeline.ingest(2, [sample(7, 2), dict(sample(7, 1), rpm=0, power=0)])
        self.assertEqual(self.rows("SELECT tick,status FROM current"), [(2, "healthy")])
        self.assertEqual(self.rows("SELECT samples,stopped_seconds FROM asset_minutes"), [(2, 1)])
        self.assertEqual(self.rows("SELECT on_time,late FROM batches"), [(1, 1)])
        self.assertFalse(self.rows("SELECT * FROM events"))

    def test_detector_requires_consecutive_ticks(self):
        for tick in (1, 2, 4, 5, 6, 7, 8):
            vibration = 4.5 if tick < 6 else 7.1
            self.pipeline.ingest(tick, [dict(sample(3, tick), vibration=vibration)])
        self.assertEqual(self.rows("SELECT tick,kind FROM events"), [(6, "warning"), (8, "critical")])
        self.pipeline.replay()
        self.assertEqual(self.rows("SELECT tick,kind FROM events"), [(6, "warning"), (8, "critical")])

    def test_resume_after_raw_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "crash.sqlite3"
            store = Pipeline(path)
            store.control(42, True)
            store.stage(1, [sample(42, 1)])
            store.db.close()
            reopened = Pipeline(path)
            try:
                reopened.recover()
                self.assertEqual(reopened.active(1), {42: 1})
                self.assertEqual(reopened.db.execute("SELECT COUNT(*) FROM readings").fetchone()[0], 1)
                self.assertEqual(reopened.db.execute("SELECT on_time FROM batches").fetchone()[0], 1)
            finally:
                reopened.db.close()

    def test_atomic_rollback_and_retry(self):
        self.db.execute(
            """CREATE TRIGGER stop_write BEFORE INSERT ON current
            BEGIN SELECT RAISE(ABORT,'injected failure'); END"""
        )
        self.pipeline.stage(1, [sample(42, 1)])
        with self.assertRaisesRegex(sqlite3.IntegrityError, "injected failure"):
            self.pipeline.recover()
        self.assertEqual(self.rows("SELECT on_time FROM batches"), [(None,)])
        self.assertFalse(self.rows("SELECT * FROM readings"))
        self.db.execute("DROP TRIGGER stop_write")
        self.pipeline.recover()
        self.assertEqual(self.rows("SELECT on_time FROM batches"), [(1,)])

    def test_control_lifecycle_and_replay(self):
        p = self.pipeline
        for _ in range(90):
            p.advance()
        p.control(42, True)
        with self.assertRaises(ValueError):
            p.control(42, True)
        for _ in range(130):
            p.advance()
        events = self.rows("SELECT asset,tick,kind FROM events WHERE asset=42 AND tick>=91 ORDER BY id")
        self.assertEqual([e[2] for e in events], ["simulation", "warning", "critical", "stopped"])
        stats = dashboard(p, 42, "floor")
        self.assertLess(stats["warningTick"], stats["stopTick"])
        counts = self.rows("SELECT SUM(late),SUM(invalid),SUM(duplicates) FROM batches")[0]
        self.assertTrue(all(x > 0 for x in counts))
        seen = self.rows("SELECT COUNT(*) FROM readings")
        p.replay()
        self.assertEqual(self.rows("SELECT COUNT(*) FROM readings"), seen)
        self.assertEqual(self.rows("SELECT on_time FROM batches ORDER BY id DESC LIMIT 1"), [(0,)])
        self.assertEqual(
            self.rows("SELECT asset,tick,kind FROM events WHERE asset=42 AND tick>=91 ORDER BY id"),
            events,
        )
        p.control(42, False)
        p.advance()
        self.assertIn(42, dashboard(p, 42, "floor")["recoveries"])
        for _ in range(100):
            p.advance()
        state = dashboard(p, 42, "floor")
        self.assertEqual(state["status"][41], "healthy")
        self.assertEqual(len(state["history"]), 120)
        self.assertGreater(state["history"][-1]["rpm"], 0)
        self.assertFalse(state["faults"] or state["recoveries"])

    def test_unpublished_history_never_expires(self):
        for tick in [1, 30, 31, 630]:
            row = sample(23, tick)
            self.pipeline.ingest(tick, [row, row])
        for table in ("readings", "exceptions", "batches"):
            self.assertEqual(self.rows(f"SELECT COUNT(*) FROM {table}"), [(4,)])

    def test_gap_never_clears_a_live_alarm(self):
        def send(tick, temp):
            self.pipeline.ingest(tick, [dict(sample(500, tick), temperature=temp)])

        for t in (1, 2, 3, 5, 6, 7):
            send(t, 40)
        self.pipeline.ingest(7, [dict(sample(500, 4), temperature=40)])
        for t in (8, 9, 11, 12):
            send(t, 26)
        self.assertEqual(self.rows("SELECT tick,kind FROM events"), [(3, "critical")])
        send(13, 26)
        self.assertEqual(self.rows("SELECT tick,kind FROM events"), [(3, "critical"), (13, "healthy")])

    def test_site_registry_and_measurement_contracts(self):
        self.pipeline.advance()
        self.assertEqual(
            self.rows("SELECT equipment,count(*) FROM readings GROUP BY equipment"),
            [("rack", 300), ("robot", 200)],
        )
        for first, last, kind in [
            (1, 100, "robot"),
            (101, 200, "rack"),
            (201, 300, "rack"),
            (301, 400, "robot"),
            (401, 500, "rack"),
        ]:
            for asset in (first, last):
                row = sample(asset, 1)
                self.assertEqual(row["equipment"], kind)
                self.assertIsNone(validate(row, 1))
        rack = sample(101, 1)
        for bad in [
            dict(rack, cpu_pct=101),
            dict(rack, asset=1),
            dict(rack, fan_rpm=2.5),
            dict(rack, rpm=10),
            dict(rack, equipment="robot"),
            dict(sample(22, 1), asset=201),
        ]:
            with self.subTest(row=bad):
                self.assertIsNotNone(validate(bad, 1))

    def test_parallel_faults_and_independent_repairs(self):
        p = self.pipeline
        for asset in (42, 142):
            p.control(asset, True)
        for _ in range(130):
            p.advance()
        for asset, field in [(42, "vibration"), (142, "temperature")]:
            result = dashboard(p, asset, "floor")
            self.assertEqual(result["rule"]["field"], field)
            self.assertLess(result["warningTick"], result["stopTick"])
            self.assertGreater(result["stopTick"], 20)
            self.assertEqual(result["status"].count("stopped"), 2)
            states = [r["kind"] for r in reversed(result["events"]) if r["asset"] == asset]
            self.assertEqual(states, ["simulation", "warning", "critical", "stopped"])
        self.assertEqual(
            self.rows("SELECT rpm, vibration, torque FROM readings WHERE asset=142 AND tick=1"),
            [(None, None, None)],
        )
        self.assertEqual(
            self.rows("SELECT cpu_pct, fan_rpm, power FROM readings WHERE asset=142 AND tick=130"),
            [(0, 0, 0)],
        )
        p.control(142, False)
        p.advance()
        self.assertEqual(dashboard(p, 142, "floor")["status"][141], "stopped")
        for _ in range(100):
            p.advance()
        statuses = dashboard(p, 142, "floor")["status"]
        self.assertEqual((statuses[41], statuses[141]), ("stopped", "healthy"))
        before = self.rows("SELECT COUNT(*) FROM readings")
        p.replay()
        self.assertEqual(self.rows("SELECT COUNT(*) FROM readings"), before)

    def test_legacy_database_is_left_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.sqlite3"
            previous = sqlite3.connect(path)
            previous.execute("CREATE TABLE readings (motor INTEGER)")
            previous.execute("INSERT INTO readings VALUES(42)")
            previous.commit()
            with self.assertRaisesRegex(ValueError, "Incompatible"):
                Pipeline(path)
            self.assertEqual(previous.execute("SELECT * FROM readings").fetchall(), [(42,)])
            self.assertEqual(previous.execute("PRAGMA user_version").fetchone()[0], 0)
            previous.close()

    def test_optional_parquet_roundtrip(self):
        try:
            import pyarrow.parquet as pq
        except ImportError:
            self.skipTest("Install PyArrow to include export checks")
        from rotor.export import snapshot

        for _ in range(18):
            self.pipeline.advance()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "export"
            snapshot(self.db, out)
            table = pq.read_table(out / "readings")
            self.assertEqual(table.num_rows, ASSETS * 18)
            self.assertEqual(len(set(table["city"].to_pylist())), 5)
            self.assertEqual(table["vibration"].null_count, 300 * 18)
            self.assertEqual(table["cpu_pct"].null_count, 200 * 18)
            self.assertEqual(table["fan_rpm"].null_count, 200 * 18)
            self.assertEqual(pq.read_table(out / "asset_minutes.parquet").num_rows, ASSETS)
            self.assertEqual(
                pq.read_table(out / "exceptions.parquet").num_rows,
                self.rows("SELECT COUNT(*) FROM exceptions")[0][0],
            )
            with self.assertRaises(FileExistsError):
                snapshot(self.db, out)
