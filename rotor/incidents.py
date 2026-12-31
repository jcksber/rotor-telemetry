"""Persistent site scheduling and independent simulator truth for each incident."""
import json
import random

from . import simulator as sim


class Incidents:
    def __init__(self, db, seed):
        self.db, self.seed = db, seed
        # Adopt open v2 incidents without resetting temperatures or manual controls.
        with db:
            for a, start in db.execute(
                """SELECT asset,start FROM faults WHERE end IS NULL
                                         AND asset NOT IN (SELECT asset FROM plans)"""
            ):
                job = db.execute("SELECT due FROM fault_schedule WHERE asset=?", (a,)).fetchone()
                last = db.execute(
                    """SELECT temperature,power,tick FROM readings WHERE asset=?
                                     ORDER BY tick DESC LIMIT 1""",
                    (a,),
                ).fetchone()
                plan = sim.Plan(
                    start, self.cause(a), f"{start}-{a}", 1.12, 63, job[0] if job else None, 10, 18
                )
                if last:
                    plan.temperature = last[0]
                    if not last[1]:
                        plan.stopped = last[2]
                self.save(a, plan)
            # v2 scheduled the next incident only when a repair completed.
            if self.enabled:
                db.execute("UPDATE fault_schedule SET asset=NULL,due=due+45 WHERE asset IS NOT NULL")
            else:
                db.execute("DELETE FROM fault_schedule WHERE asset IS NOT NULL")

    def load(self):
        return {a: sim.Plan(**json.loads(data)) for a, data in self.db.execute("SELECT * FROM plans")}

    def save(self, a, plan):
        self.db.execute("INSERT OR REPLACE INTO plans VALUES(?,?)", (a, json.dumps(vars(plan))))

    @staticmethod
    def cause(asset):
        return "cooling" if sim.equipment(asset) == "rack" else "bearing"

    @property
    def enabled(self):
        row = self.db.execute("SELECT enabled FROM automation WHERE id=1").fetchone()
        return bool(row and row[0])

    def switch(self, on, tick):
        if type(on) is not bool:
            raise ValueError("Expected an on/off value")
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO automation VALUES(1,?)", (on,))
            if not on:
                self.db.execute("DELETE FROM fault_schedule")
                return
            sites = list(range(len(sim.SITES)))
            rng = random.Random(self.seed + tick * 3011)
            rng.shuffle(sites)
            due = tick + rng.randint(2, 6)
            for site in sites:
                self.db.execute(
                    "INSERT OR IGNORE INTO fault_schedule(site,due) VALUES(?,?)", (site, due)
                )
                due += rng.randint(12, 19)

    def label(self, a, tick, p, phase, origin=None):
        source = origin or ("automatic" if p.due else "simulation")
        self.db.execute(
            """INSERT INTO labels(asset,tick,start,phase,cause,origin,group_id,severity,ramp_seconds)
                           VALUES(?,?,?,?,?,?,?,?,?)""",
            (a, tick, p.start, phase, p.cause, source, p.group_id, p.severity, p.ramp),
        )
        if phase in ("start", "repair"):
            detail = p.cause.replace("_", " ") + (
                " fault began" if phase == "start" else " repair started"
            )
            self.db.execute(
                "INSERT INTO events(tick,asset,kind,message) VALUES(?,?,?,?)",
                (tick, a, source, detail.capitalize()),
            )

    def start(self, a, tick, cause, group, severity, ramp, due, rng):
        plan = sim.Plan(tick, cause, group, severity, ramp, due, rng.randint(7, 15), rng.randint(12, 26))
        prior = self.db.execute(
            "SELECT temperature FROM readings WHERE asset=? ORDER BY tick DESC LIMIT 1", (a,)
        ).fetchone()
        if prior:
            plan.temperature = prior[0] - sim.profile(a)[1]
        self.db.execute("INSERT INTO faults VALUES(?,?,NULL)", (a, tick))
        self.label(a, tick, plan, "start")
        self.save(a, plan)
        return plan

    def repair(self, a, tick, p, origin):
        p.repair = tick
        self.db.execute("UPDATE faults SET end=? WHERE asset=? AND end IS NULL", (tick, a))
        self.label(a, tick, p, "repair", origin)
        self.save(a, p)

    def manual(self, a, inject, tick):
        plans = self.load()
        if inject:
            if a in plans:
                raise ValueError("Asset already has an active fault or is restarting")
            rng = random.Random(self.seed + tick * 809 + a)
            self.start(a, tick, self.cause(a), f"{tick}-{a}", 1.24, rng.randint(44, 98), None, rng)
        elif a in plans and plans[a].repair is None:
            if plans[a].cause == "power_loss":
                raise ValueError("Site power is restored automatically")
            self.repair(a, tick, plans[a], "simulation")
        else:
            raise ValueError("Asset has no active fault")

    def outage(self, site, tick, plans, rng):
        """Cut the entire site, even when some machines are already in service jobs."""
        group = f"{tick}-site-{site}"
        due = tick + rng.randint(8, 35)
        first = site * sim.PER_SITE + 1
        for asset in range(first, first + sim.PER_SITE):
            if asset not in plans:
                plans[asset] = self.start(asset, tick, "power_loss", group, 0.0, 1, due, rng)
            else:
                # An overlapping interruption is a separate observation. Preserve the
                # original cause, start time, repair owner and outstanding work.
                marker = sim.Plan(tick, "power_loss", group, 0.0, 1, due, 0, 0)
                last = self.db.execute("SELECT status FROM current WHERE asset=?", (asset,)).fetchone()
                phase = "already_off" if last and last[0] == "stopped" else "interrupted"
                self.label(asset, tick, marker, phase)
            plans[asset].grid_until = due

    def schedule(self, site, tick, plans):
        rng = random.Random(self.seed + tick * 2203 + site)
        first = site * sim.PER_SITE + 1
        available = [a for a in range(first, first + sim.PER_SITE) if a not in plans]
        wait = rng.randint(45, 135)
        # The outage draw is independent of how many assets are eligible.
        # Retain the v3 random draw order so existing seeds can be compared.
        pool = available or range(first, first + sim.PER_SITE)
        a = rng.choices(pool, weights=[1 + 2 * sim.profile(i)[0] for i in pool])[0]
        pick = rng.random()
        if pick < 0.018:
            self.outage(site, tick, plans, rng)
            wait = rng.randint(63, 195)
        elif available:
            cause, targets = self.cause(a), [a]
            if pick < 0.21:
                cause = "cooling_zone" if sim.equipment(a) == "rack" else "line_overload"
                line = (a - 1) // 10
                left = max(line * 10 + 1, min(a - 2, line * 10 + 5))
                targets = [i for i in range(left, left + 6) if i in available]
            if pick >= 0.96:
                cause = "psu_trip" if sim.equipment(a) == "rack" else "drive_trip"
                plans[a] = self.start(
                    a, tick, cause, f"{tick}-{a}", 0.0, 1, tick + rng.randint(15, 70), rng
                )
            else:
                ramp = rng.randint(35, 122)
                severity = rng.uniform(0.36, 0.79) if rng.random() < 0.32 else rng.uniform(1.03, 1.30)
                due = tick + ramp + rng.randint(12, 43)
                for i in targets:
                    plans[i] = self.start(
                        i,
                        tick,
                        cause,
                        f"{tick}-{a}",
                        severity * rng.uniform(0.92, 1.08),
                        round(ramp * rng.uniform(0.88, 1.12)),
                        due,
                        rng,
                    )
            wait = rng.randint(63, 195)
        self.db.execute("UPDATE fault_schedule SET due=? WHERE site=?", (tick + wait, site))

    def generate(self, tick, epoch):
        plans = self.load()
        for (site,) in self.db.execute(
            "SELECT site FROM fault_schedule WHERE due<=? ORDER BY site", (tick,)
        ).fetchall():
            self.schedule(site, tick, plans)
        for a, p in plans.items():
            if p.due and p.due <= tick and p.repair is None:
                self.repair(a, tick, p, "automatic")
        delayed = [json.loads(row[0]) for row in self.db.execute("SELECT packet FROM delayed")]
        rows, held = sim.produce(tick, plans, delayed, self.seed, epoch)
        self.db.execute("DELETE FROM delayed")
        self.db.executemany(
            "INSERT INTO delayed VALUES(?,?)", [(r["asset"], json.dumps(r)) for r in held]
        )
        for a, p in plans.items():
            if p.stopped == tick:
                self.label(a, tick, p, "shutdown")
            if p.finished(tick):
                self.label(a, tick, p, "restored")
                self.db.execute("DELETE FROM plans WHERE asset=?", (a,))
            else:
                self.save(a, p)
        return rows
