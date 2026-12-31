import random
import tempfile
import unittest
from pathlib import Path

import pyarrow.parquet as pq

from rotor import history, simulator
from rotor.pipeline import Pipeline
from rotor.server import dashboard


def draw_for(site, tick, predicate):
    for seed in range(10000):
        rng = random.Random(seed + tick * 2203 + site)
        rng.randint(45, 135)
        rng.random()
        if predicate(rng.random()):
            return seed
    raise AssertionError("No matching draw")


def schedule_only(p, site, tick):
    with p.db:
        p.db.execute("INSERT OR REPLACE INTO fault_schedule(site,due) VALUES (?,?)", (site, tick))


class ModelV4(unittest.TestCase):
    def test_outage_with_stopped_running_and_recovering_equipment_survives_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fleet.sqlite3"
            seed = draw_for(0, 125, lambda x: x < 0.018)
            p = Pipeline(path, seed=seed)
            self.addCleanup(p.db.close)
            p.control(48, True)
            for _ in range(122):
                p.advance()
            self.assertEqual(dashboard(p, 48, "floor")["status"][47], "stopped")
            p.control(49, True)
            p.advance()
            p.control(49, False)
            p.control(50, True)
            p.advance()
            schedule_only(p, 0, 125)
            p.advance()
            until = dashboard(p, 48, "floor")["outageUntil"][48]
            self.assertEqual(p.active(p.tick)[48], 1)
            self.assertIsNone(p.incidents.load()[48].due)
            self.assertEqual(p.incidents.load()[49].repair, 124)
            self.assertEqual(p.incidents.load()[50].start, 124)
            self.assertEqual(
                p.db.execute(
                    "select count(distinct asset) from labels where cause='power_loss' and tick=125"
                ).fetchone()[0],
                100,
            )
            self.assertEqual(
                p.db.execute("select phase from labels where asset=48 and tick=125").fetchone()[0],
                "already_off",
            )
            self.assertEqual(
                p.db.execute("select phase from labels where asset=50 and tick=125").fetchone()[0],
                "interrupted",
            )
            with self.assertRaises(ValueError):
                p.control(1, False)
            p.set_random(False)
            p.db.close()
            p = Pipeline(path)
            self.addCleanup(p.db.close)
            for _ in range(103):
                p.advance()
            n, watts = p.db.execute(
                "select count(*),sum(power) from readings where asset<=100 and tick>=125 and tick<?",
                (until,),
            ).fetchone()
            self.assertEqual((n, watts), ((until - 125) * 100, 0))
            self.assertEqual(p.active(p.tick), {48: 1, 50: 124})
            self.assertEqual(dashboard(p, 49, "floor")["status"][48], "healthy")
            self.assertFalse(dashboard(p, 48, "floor")["outageUntil"])
            self.assertEqual(
                p.db.execute(
                    "select count(*) from labels where asset=48 and phase='shutdown'"
                ).fetchone()[0],
                1,
            )

    def test_all_assets_busy_do_not_block_grid_failure(self):
        seed = draw_for(1, 1, lambda x: x < 0.018)
        p = Pipeline(seed=seed)
        self.addCleanup(p.db.close)
        for a in range(101, 201):
            p.control(a, True)
        schedule_only(p, 1, 1)
        p.advance()
        self.assertEqual(len(dashboard(p, 101, "floor")["outageUntil"]), 100)
        self.assertTrue(all(plan.due is None for plan in p.incidents.load().values()))
        self.assertEqual(
            p.db.execute("select sum(power) from readings where asset between 101 and 200").fetchone()[
                0
            ],
            0,
        )

    def test_unexpected_trips_resolve_automatically(self):
        for site, cause in ((0, "drive_trip"), (2, "psu_trip")):
            p = Pipeline(seed=draw_for(site, 1, lambda x: x >= 0.96))
            self.addCleanup(p.db.close)
            schedule_only(p, site, 1)
            p.advance()
            p.set_random(False)
            a = next(iter(p.active(1)))
            self.assertEqual(p.incidents.load()[a].cause, cause)
            for _ in range(130):
                p.advance()
            self.assertEqual(
                list(
                    map(
                        tuple,
                        p.db.execute(
                            "select phase,tick from labels where asset=? order by id limit 2", (a,)
                        ),
                    )
                ),
                [("start", 1), ("shutdown", 1)],
            )
            self.assertFalse(p.incidents.load())
            self.assertEqual(dashboard(p, a, "floor")["status"][a - 1], "healthy")

    def test_transient_can_raise_warning_without_injecting_a_fault(self):
        for site in (0, 1):
            observed = False
            for block in range(16):
                ticks = range(240 * block + 1, 240 * (block + 1))
                target = simulator.site_conditions(site, ticks.start, 42, 0)[3]
                asset = site * 100 + target + 1
                rows = [simulator.sample(asset, t, seed=42) for t in ticks]
                self.assertTrue(all(s["power"] > 0 for s in rows))
                above = [s["temperature"] >= 30 if site else s["vibration"] >= 4.5 for s in rows]
                if any(all(above[i : i + 3]) for i in range(len(above) - 2)):
                    observed = True
                    break
            self.assertTrue(observed)

    def test_old_unpublished_samples_keep_their_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fleet.sqlite3"
            old = Pipeline(path, seed=42)
            old.ingest(1, [simulator.sample(42, 1)])
            with old.db:
                old.db.execute("DROP TABLE model_epochs")
            old.db.close()
            p = Pipeline(path)
            p.ingest(2, [simulator.sample(42, 2), simulator.sample(142, 1)])
            p.db.close()
            p = Pipeline(path)
            self.addCleanup(p.db.close)
            p.ingest(3, [simulator.sample(42, 3)])
            self.assertTrue(history.flush(p.db, p.archive))
            rows = pq.read_table(p.archive / "readings").to_pylist()
            self.assertEqual(
                sorted((r["tick"], r["model_version"]) for r in rows), [(1, 3), (1, 3), (2, 4), (3, 4)]
            )
