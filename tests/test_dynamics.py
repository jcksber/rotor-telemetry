import random
import unittest
from unittest.mock import patch

from rotor import simulator
from rotor.pipeline import Pipeline
from rotor.server import Server


class SimulationTests(unittest.TestCase):
    def test_outage_then_gradual_restart(self):
        # A seeded scheduler draw initiates a whole-site power cut.
        seed = next(i for i in range(10000) if self.outage_draw(i))
        p = Pipeline(seed=seed)
        self.addCleanup(p.db.close)
        p.set_random(True)
        with p.db:
            p.db.execute("UPDATE fault_schedule SET due=999")
            p.db.execute("UPDATE fault_schedule SET due=1 WHERE site=1")
        p.advance()
        self.assertEqual(len(p.active(1)), 100)
        self.assertEqual(
            p.db.execute("SELECT count(*) FROM current WHERE status='stopped'").fetchone()[0], 100
        )
        self.assertEqual(p.db.execute("SELECT count(distinct group_id) FROM labels").fetchone()[0], 1)
        p.set_random(False)
        for _ in range(94):
            p.advance()
        self.assertFalse(p.incidents.load())
        self.assertTrue(
            p.db.execute(
                "SELECT count(*) FROM readings WHERE asset=101 AND power>0 AND power<3"
            ).fetchone()[0]
        )
        self.assertEqual(
            p.db.execute("SELECT count(*) FROM labels WHERE phase='restored'").fetchone()[0], 100
        )

    @staticmethod
    def outage_draw(seed):
        rng = random.Random(seed + 2204)
        rng.randint(45, 135)
        rng.random()
        return rng.random() < 0.018

    def test_repair_temperature_continuity(self):
        for a in [42, 142]:
            cause = "bearing" if a == 42 else "cooling"
            plan = simulator.Plan(1, cause, "example", 1.25, 45, None, 8, 20)
            previous = None
            for tick in range(1, 140):
                if tick == 64:
                    self.assertIsNotNone(plan.stopped)
                    plan.repair = tick
                row = simulator.sample(a, tick, plan, seed=42)
                if previous:
                    self.assertLess(abs(previous - row["temperature"]), 2.1)
                previous = row["temperature"]
                if tick == 64:
                    self.assertEqual(row["power"], 0)
            self.assertTrue(plan.finished(tick))
            self.assertGreater(row["power"], 0)

    def test_rack_fan_variation_and_reproducibility(self):
        rows = [simulator.sample(105, t, seed=8) for t in range(50)]
        self.assertEqual(rows, [simulator.sample(105, t, seed=8) for t in range(50)])
        deviations = [r["fan_rpm"] - 3100 - 33 * r["cpu_pct"] for r in rows]
        self.assertGreater(max(deviations) - min(deviations), 300)

    def test_unattended_clock_respects_pause_and_disk_guard(self):
        p = Pipeline(seed=42)
        self.addCleanup(p.db.close)
        with patch("rotor.server.ThreadingHTTPServer.__init__", return_value=None):
            server = Server(0, p)
        server.last_seen = -50
        server.next_tick = 0
        server.service_actions()
        self.assertEqual(p.tick, 0)
        server.command("unattended", 42, True)
        server.next_tick = 0
        server.service_actions()
        self.assertEqual(p.tick, 1)
        server.command("pause", 42, None)
        server.next_tick = 0
        server.service_actions()
        self.assertEqual(p.tick, 1)
        server.command("play", 42, None)
        server.next_tick = server.check_at = 0
        with patch.object(server, "check_space", side_effect=OSError("low disk")):
            server.service_actions()
        self.assertEqual(p.tick, 1)
        self.assertTrue(server.paused)
        self.assertEqual(server.storage_error, "low disk")
