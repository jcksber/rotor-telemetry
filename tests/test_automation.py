import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from rotor.pipeline import Pipeline
from rotor.server import UI_VERSION, dashboard, outdated
from rotor.simulator import PER_SITE, SITES, sample


class AutomationTests(unittest.TestCase):
    def setUp(self):
        self.p = Pipeline(seed=5)
        self.addCleanup(self.p.db.close)

    def advance(self, ticks):
        for _ in range(ticks):
            self.p.advance()

    def test_all_sites_cycle_without_manual_input(self):
        p = self.p
        p.start_live()
        self.advance(235)
        first = p.db.execute(
            """SELECT (asset-1)/100 AS site,min(start) AS first
                                 FROM faults GROUP BY site ORDER BY first"""
        ).fetchall()
        self.assertEqual({r[0] for r in first}, set(range(len(SITES))))
        self.assertTrue(2 <= first[0][1] <= 6)
        self.assertTrue(all(12 <= b[1] - a[1] <= 19 for a, b in zip(first, first[1:])))
        shared = p.db.execute(
            """SELECT group_id,count(*) FROM labels WHERE phase='start'
                              GROUP BY group_id HAVING count(*)>1"""
        ).fetchall()
        self.assertTrue(shared)
        self.assertGreater(
            p.db.execute(
                "SELECT count(distinct tick-start) FROM labels WHERE phase='shutdown'"
            ).fetchone()[0],
            1,
        )
        self.assertTrue(
            p.db.execute(
                """SELECT count(*) FROM faults f WHERE end is not null AND NOT EXISTS
                      (SELECT 1 FROM labels l WHERE l.start=f.start AND l.asset=f.asset AND l.phase='shutdown')"""
            ).fetchone()[0]
        )

    def test_switch_stops_new_starts_but_repairs_complete(self):
        p = self.p
        p.control(42, True)
        p.start_live()
        self.advance(10)
        state = dashboard(p, 42, "floor")
        self.assertTrue(state["randomFaults"])
        self.assertEqual(len(state["autoRepairs"]), 1)
        self.assertNotIn(42, state["autoRepairs"])
        p.set_random(False)
        self.advance(200)
        self.assertEqual(p.active(p.tick), {42: 1})
        self.assertFalse(p.random_enabled)
        self.assertEqual(p.db.execute("SELECT COUNT(*) FROM faults").fetchone()[0], 2)
        p.set_random(True)
        self.advance(10)
        # One new incident can affect a whole row.
        self.assertIn(42, p.active(p.tick))
        self.assertEqual(
            p.db.execute(
                "SELECT COUNT(DISTINCT group_id) FROM labels WHERE phase='start' AND tick>210"
            ).fetchone()[0],
            1,
        )
        self.assertGreater(len(p.active(p.tick)), 1)

    def test_early_repair_cannot_clear_later_manual_fault(self):
        p = self.p
        p.start_live()
        self.advance(10)
        asset = next(iter(p.active(p.tick)))
        p.control(asset, False)
        p.advance()
        self.assertFalse(p.active(p.tick))
        with self.assertRaises(ValueError):
            p.control(asset, True)
        p.set_random(False)
        self.advance(90)
        p.control(asset, True)
        start = p.tick + 1
        p.advance()
        self.advance(200)
        self.assertEqual(p.active(p.tick)[asset], start)
        self.assertNotIn(asset, dashboard(p, asset, "floor")["autoRepairs"])

    def test_schedule_survives_restart_and_batch_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run.sqlite3"
            p = Pipeline(path, seed=42)
            p.start_live()
            first_tick = p.db.execute("SELECT MIN(due) FROM fault_schedule").fetchone()[0]
            for _ in range(first_tick - 1):
                p.advance()
            with patch.object(p, "recover", side_effect=RuntimeError("simulate exit")):
                with self.assertRaises(RuntimeError):
                    p.advance()
            p.db.close()
            p = Pipeline(path)
            try:
                p.start_live()
                before = dashboard(p, 1, "floor")
                self.assertEqual(len(before["autoRepairs"]), 1)
                p.replay()
                after = dashboard(p, 1, "floor")
                for key in ("tick", "events", "faults", "autoRepairs"):
                    self.assertEqual(before[key], after[key])
                p.set_random(False)
            finally:
                p.db.close()
            p = Pipeline(path)
            try:
                p.start_live()
                self.assertFalse(p.random_enabled)
            finally:
                p.db.close()

    def test_legacy_requests_and_incomplete_telemetry(self):
        self.assertTrue(outdated({"motor": ["42"]}))
        self.assertTrue(outdated({"ui": ["0"]}))
        self.assertFalse(outdated({"ui": [str(UI_VERSION)]}))
        self.assertFalse(outdated({"asset": ["142"]}))
        self.p.ingest(1, [sample(142, 1)])
        state = dashboard(self.p, 1, "floor")
        self.assertEqual(state["status"][0], "unknown")
        self.assertEqual(state["status"][141], "healthy")
        self.assertEqual(state["history"], [])
        self.assertFalse(state["randomFaults"])
