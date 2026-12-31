"""Seeded site demand, individual sensors and persistent incident physics."""
from dataclasses import dataclass
from functools import lru_cache
import math
import random

SITES = (
    {"city": "Detroit", "equipment": "robot", "offset": -5},
    {"city": "Chicago", "equipment": "rack", "offset": -6},
    {"city": "Austin", "equipment": "rack", "offset": -6},
    {"city": "Fremont", "equipment": "robot", "offset": -8},
    {"city": "Boston", "equipment": "rack", "offset": -5},
)
PER_SITE = 100
ASSETS = len(SITES) * PER_SITE


def equipment(asset):
    return SITES[(asset - 1) // PER_SITE]["equipment"]


def clip(x, low=0.0, high=1.0):
    return max(low, min(high, x))


@lru_cache(maxsize=ASSETS)
def profile(asset):
    # Stable differences in service age, probe offset and controller calibration.
    rng = random.Random(asset * 1283)
    return rng.random(), rng.uniform(-0.8, 0.8), rng.uniform(0.94, 1.06)


@lru_cache(maxsize=32)
def site_conditions(site, tick, seed, epoch):
    hour = ((epoch + tick) / 3600 + SITES[site]["offset"]) % 24
    afternoon = math.cos((hour - 15) * math.tau / 24)
    ambient = 22 + 2.3 * afternoon + 0.8 * math.sin(tick / 215 + site)
    # Independent, smoothly bounded production or computing surges.
    block, pos = divmod(tick, 240)
    rng = random.Random(seed + block * 103 + site)
    pulse = max(0, 1 - abs(pos - rng.randint(30, 210)) / rng.randint(8, 28))
    surge = pulse * rng.uniform(0.12, 0.48)
    day = clip(min(hour - 5, 23 - hour))
    # A brief, non-fault load transient can look like an early warning.
    # The affected slot and timing vary for each four-minute block.
    slot = rng.randrange(PER_SITE)
    pulse_at = rng.randint(20, 220)
    transient = rng.uniform(0.80, 1.16) * max(0.0, 1 - abs(pos - pulse_at) / 12)
    return ambient, day, surge, slot, transient


@dataclass
class Plan:
    start: int
    cause: str
    group_id: str
    severity: float
    ramp: int
    due: int | None
    inspection: int
    restart: int
    temperature: float | None = None
    stopped: int | None = None
    repair: int | None = None
    restart_at: int | None = None
    last_load: float = 1.0
    # Independent supply interruption on an asset with an existing incident.
    grid_until: int | None = None

    def progress(self, tick, rack):
        """Return degradation and permitted load. Never energize a hot stopped unit."""
        age = max(0, tick - self.start)
        if self.cause in ("power_loss", "drive_trip", "psu_trip"):
            # A protective trip is abrupt. There is no preceding wear or heat ramp.
            self.stopped = self.start
            if self.repair is None:
                self.last_load = 0.0
                return 0.0, 0.0
        if self.repair is None:
            loss = self.severity * min(1, age / self.ramp) ** (1.25 if rack else 1.55)
            self.last_load = 0.0 if self.stopped else 1.0
            return loss, self.last_load
        if self.restart_at is None:
            if self.stopped:
                safe = self.temperature is None or self.temperature < (29 if rack else 66)
                if tick - self.repair >= self.inspection and safe:
                    self.restart_at = tick
                self.last_load = 0.0
            else:
                # A running unit can be serviced under reduced load.
                self.last_load = max(0.35, self.last_load - 0.12)
                if tick - self.repair >= self.inspection:
                    self.restart_at = tick
        if self.restart_at is not None:
            base = 0.0 if self.stopped else 0.35
            self.last_load = base + (1 - base) * clip((tick - self.restart_at) / self.restart)
        if not self.severity:
            return 0.0, self.last_load
        at_repair = self.severity * min(1, (self.repair - self.start) / self.ramp) ** (
            1.25 if rack else 1.55
        )
        return at_repair * max(0.0, 1 - (tick - self.repair + 1) / self.inspection), self.last_load

    def finished(self, tick):
        return (
            self.restart_at is not None
            and tick >= self.restart_at + self.restart + 12
            and (not self.grid_until or tick >= self.grid_until + 12)
        )


def sample(asset, tick, plan=None, *, seed=0, epoch=0):
    """Only a physical incident changes mutable state. Replay uses saved packets."""
    site = (asset - 1) // PER_SITE
    kind = SITES[site]["equipment"]
    rack = kind == "rack"
    phase = asset * 2.39996
    age, bias, gain = profile(asset)
    ambient, day, burst, slot, transient = site_conditions(site, tick, seed, epoch)
    if plan or (asset - 1) % PER_SITE != slot:
        transient = 0.0
    rng = random.Random((tick << 64) + (asset << 48) + seed)
    noise = rng.uniform
    loss, scale = plan.progress(tick, rack) if plan else (0.0, 1.0)
    if plan and plan.grid_until:
        # The supply cut overrides output without replacing maintenance state.
        # A unit cannot restart early, even if its own repair has completed.
        scale = min(scale, clip((tick - plan.grid_until) / 12))
    if rack:
        load = (
            clip(
                49
                + 13 * day
                + 15 * math.sin(tick / 17 + phase)
                + 8 * math.sin(tick / 5 - phase)
                + 66 * burst
                + noise(-5, 5),
                4,
                99,
            )
            * scale
        )
        nominal = 22 + 0.55 * (ambient - 22) + 1.2 * math.cos(phase) + 0.04 * (load - 60) + 4 * burst
        target = nominal + (22 + 3 * age) * loss + 10 * transient
    else:
        duty = clip(
            0.49
            + 0.29 * math.sin(tick / 2.5 + phase)
            + 0.16 * math.sin(tick / 5 + phase)
            + 0.4 * burst
            + noise(-0.025, 0.025)
        ) * (0.57 + 0.43 * day)
        nominal = (
            50
            + 7 * day
            + 4 * math.cos(phase)
            + 1.7 * math.sin(tick / 9 + phase)
            + 9 * burst
            + ambient
            - 22
        )
        target = nominal + 33 * loss
    temperature = target
    if plan:
        last = plan.temperature if plan.temperature is not None else nominal
        if scale == 0:
            target = ambient + (0 if rack else 2)
            rate = (0.12 if rack else 0.041) if plan.repair else (0.018 if rack else 0.006)
        else:
            rate = 0.24 if rack else 0.14
        temperature = last + clip((target - last) * rate, -1.45, 1.45)
        plan.temperature = temperature
    probe = temperature + bias + noise(-0.27, 0.27)
    if rack:
        cpu = load * (1 - 0.68 * clip((temperature - 32) / 11))
        fan = max(
            0,
            round(
                ((3150 + 31 * load + 130 * (ambient - 22)) * gain + noise(-330, 330))
                * max(0.07, 1 - 0.79 * loss)
                * scale
            ),
        )
        power = max(0.0, (3.4 * scale + 0.14 * cpu) * gain + noise(-0.21, 0.21) * scale)
        # Equipment protection responds to physical heat, independently of the alarm.
        trip = temperature >= 44.5 - 2 * age + 1.5 * math.sin(phase)
        if not scale or trip:
            cpu = power = fan = 0
        exhaust = (
            probe + 3 * scale + 0.46 * power + 0.48 * max(0, temperature - nominal) + noise(0.01, 0.45)
        )
        values = dict(cpu_pct=round(cpu, 2), fan_rpm=fan, exhaust_c=round(exhaust, 2))
    else:
        vibration = max(
            0.08,
            1.45
            + 0.6 * age
            + 0.32 * math.sin(tick / 4 + phase)
            + 0.35 * duty
            + 3.75 * burst
            + 3.3 * transient
            + noise(-0.32, 0.32)
            + 8.8 * loss,
        )
        rpm = round((650 + 1450 * duty) * scale)
        torque = (6 + 11 * (1 - duty) + 5 * loss + 3 * burst + noise(-0.5, 0.5)) * scale
        power = torque * rpm * math.tau / 60000 / noise(0.84, 0.94) + 0.3 * scale
        trip = vibration > 10.4 - age + 0.6 * math.cos(phase) or temperature >= 91
        vibration *= scale
        if not scale or trip:
            rpm = power = torque = vibration = 0
        values = dict(vibration=round(vibration, 2), rpm=rpm, torque=round(torque, 2))
    if plan and scale and trip and not plan.stopped and plan.repair is None:
        plan.stopped = tick
    return dict(
        v=2,
        asset=asset,
        equipment=kind,
        tick=tick,
        temperature=round(probe, 2),
        power=round(power, 2),
        **values
    )


def produce(tick, plans, delayed, seed, epoch):
    """Persist the actual delayed sample, including the pre-repair sensor state."""
    rows = [sample(a, tick, plans.get(a), seed=seed, epoch=epoch) for a in range(1, ASSETS + 1)]
    rng = random.Random(seed + tick * 18013)
    held = []
    if rng.random() < 1 / 17:
        held.append(rows.pop(rng.randrange(len(rows))))
    if rng.random() < 1 / 7:
        rows.append(rng.choice(rows))
    if rng.random() < 1 / 11:
        rows.append(dict(rng.choice(rows), temperature=-999))
    rows.extend(delayed)
    return rows, held
