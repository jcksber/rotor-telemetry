PRAGMA journal_mode = WAL;
PRAGMA synchronous = FULL;
PRAGMA busy_timeout = 5000;

-- Raw delivery log. NULL on_time is a durable pending batch.
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY, tick INTEGER NOT NULL, payload TEXT NOT NULL,
    on_time INTEGER, late INTEGER, duplicates INTEGER, invalid INTEGER
);
CREATE TABLE IF NOT EXISTS readings (
    asset INTEGER NOT NULL, tick INTEGER NOT NULL,
    equipment TEXT NOT NULL CHECK (equipment IN ('robot', 'rack')),
    temperature REAL NOT NULL, power REAL NOT NULL,
    vibration REAL, rpm INTEGER, torque REAL,
    cpu_pct REAL, fan_rpm INTEGER, exhaust_c REAL,
    PRIMARY KEY (asset, tick)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS readings_tick ON readings (tick);

CREATE TABLE IF NOT EXISTS current (
    asset INTEGER PRIMARY KEY, tick INTEGER NOT NULL,
    warning_run INTEGER NOT NULL, critical_run INTEGER NOT NULL, status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exceptions (
    batch INTEGER NOT NULL, reason TEXT NOT NULL, detail TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS exceptions_batch ON exceptions (batch);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, tick INTEGER NOT NULL, asset INTEGER NOT NULL,
    kind TEXT NOT NULL, message TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS faults (
    asset INTEGER NOT NULL, start INTEGER NOT NULL, end INTEGER, PRIMARY KEY (asset, start)
);
CREATE VIEW IF NOT EXISTS asset_minutes AS
SELECT asset, equipment, (tick - 1) / 60 AS minute, COUNT(*) AS samples,
       AVG(temperature) AS avg_temperature, MAX(temperature) AS max_temperature,
       AVG(power) AS avg_power, AVG(vibration) AS avg_vibration,
       MAX(vibration) AS max_vibration, AVG(torque) AS avg_torque,
       AVG(rpm) AS avg_rpm, AVG(cpu_pct) AS avg_cpu_pct,
       AVG(fan_rpm) AS avg_fan_rpm, AVG(exhaust_c) AS avg_exhaust_c,
       SUM(CASE WHEN power = 0 THEN 1 ELSE 0 END) AS stopped_seconds
FROM readings GROUP BY asset, equipment, (tick - 1) / 60;

-- Empty until an interactive run begins. Demo and batch replay never start a scheduler.
CREATE TABLE IF NOT EXISTS automation (
    id INTEGER PRIMARY KEY CHECK (id = 1), enabled INTEGER NOT NULL CHECK (enabled IN (0, 1))
);
-- A null asset means "start a fault at due". An assigned asset means "repair it at due".
CREATE TABLE IF NOT EXISTS fault_schedule (
    site INTEGER PRIMARY KEY, asset INTEGER UNIQUE, due INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS active_faults ON faults(asset) WHERE end IS NULL;

-- Archive delivery checkpoints belong to the database, including across restarts.
CREATE TABLE IF NOT EXISTS run (
    id INTEGER PRIMARY KEY CHECK(id=1), run_id TEXT NOT NULL, seed INTEGER NOT NULL,
    epoch_us INTEGER NOT NULL, first_tick INTEGER NOT NULL, legacy_through INTEGER NOT NULL,
    unattended INTEGER NOT NULL DEFAULT 0
);
-- The generating model can change across restarts of the same run.
CREATE TABLE IF NOT EXISTS model_epochs (
    version INTEGER PRIMARY KEY, first_tick INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS publications (
    first_batch INTEGER PRIMARY KEY, last_batch INTEGER NOT NULL, through_tick INTEGER NOT NULL,
    last_event INTEGER NOT NULL, last_label INTEGER NOT NULL, files TEXT
);
CREATE TABLE IF NOT EXISTS plans (asset INTEGER PRIMARY KEY, state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS delayed (asset INTEGER PRIMARY KEY, packet TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS labels (
    id INTEGER PRIMARY KEY, asset INTEGER NOT NULL, tick INTEGER NOT NULL, start INTEGER NOT NULL,
    phase TEXT NOT NULL, cause TEXT NOT NULL, origin TEXT NOT NULL, group_id TEXT NOT NULL,
    severity REAL, ramp_seconds INTEGER
);
CREATE INDEX IF NOT EXISTS events_by_asset ON events(asset,tick);
CREATE INDEX IF NOT EXISTS faults_by_end ON faults(end);
CREATE INDEX IF NOT EXISTS pending_batches ON batches(id) WHERE on_time IS NULL;
CREATE INDEX IF NOT EXISTS batch_time ON batches(tick);
