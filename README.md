# Rotor · Industrial telemetry lab

Rotor streams five measurements per simulated second from each of 500 assets. Detroit and Fremont operate 100 industrial robots each. Chicago, Austin and Boston run 100 server racks each. The dashboard shows the live fleet, delivery quality and archived history.

![Rotor facilities dashboard](docs/rotor.png)

## Start locally

Run these commands from the project directory with Python 3.12 and uv. Skip the first two commands if the local environment is installed.

```sh
uv venv --python 3.12
uv pip install -r requirements.txt
python3.12 -m rotor
```

Open [localhost:8765](http://localhost:8765). Add `--paused` to start with the clock stopped. The launcher uses the project environment when the current interpreter lacks PyArrow. Use Ctrl+C to finish the current archive and stop. Running one writer per database is supported. New runs get their own ID. To try an independent seeded scenario, use a fresh path.

```sh
.venv/bin/python -m rotor --database data/scenarios/trial.sqlite3 --port 8767 --seed 42
```

- **Facilities** lets you select a city, inspect a machine and watch two minutes of sensor history. Blue incident links indicate simulated faults that the detector has yet to flag. The floor lamps use measured status. Choose **Start repair** to begin recovery early.
- **Random faults** schedules incidents at each site. Turning it off lets existing automatic repairs finish. Manual faults wait for a manual repair. Multiple tabs share controls, clock and database.
- **Pipeline** shows the permanent archive separately from recent delivery counts. **Archive now** publishes queued deliveries. **Replay last batch** leaves accepted sensor data unchanged and preserves duplicate attempts in the raw log.
- **Unattended mode** under Pipeline keeps the clock running while the tab is closed, as long as the server is running and the computer is awake. It is off on a new database and is saved across restarts. Use `--unattended` or `--no-unattended` at launch to override. Without it, the clock idles after 45 seconds without dashboard requests. Pause works in either mode. Manual controls advance until the selected asset reports.
- **Event log** shows the 100 most recent control and detector transitions across all sites.

## Historical data comes first

The default database is `data/fleet.sqlite3`. Back up the database using SQLite backup together with the entire `data/history/` directory. A pre-existing pump project in `data/factory.sqlite3` is separate. Never combine running copies of the same database. A copy retains its original run ID.

1. A SQLite WAL transaction durably records the raw batch, incident state, scheduled work and any sensor held for delayed delivery. A second transaction validates, deduplicates and classifies packets and checkpoints the batch. Startup consumes pending deliveries.
2. Every 300 simulated seconds a worker publishes new deliveries to compressed Parquet files beside the database under `history/`. Startup, pause, idle, normal shutdown and **Archive now** also trigger publication. Each file is staged outside the ingestion directories, read back with page checks, and linked into place without overwriting existing files. A SQLite transaction records checksums and high-water marks after all datasets succeed. An interrupted attempt resumes the reserved range with the same filenames.
3. Only verified, published data ages out of the SQLite dashboard cache, normally after 600–629 seconds. If publication fails the source remains queued, an alert appears and **Retry archive** retries it. The clock pauses when free space drops below 2 GiB. Free space and resume with Play. No automatic archive expiry is configured. Local files still need an independent backup.
4. Upgrading a mixed-fleet v2 database retains available readings, raw deliveries, exceptions, fault intervals and events, including events older than the first available sample. Earlier deleted readings cannot be reconstructed. Legacy wall-clock arrival times remain null. Keep model versions separate in comparisons.

An isolated hour with 1.8 million sensor rows used roughly 49 MB across the five compressed datasets. At that rate, continuous 1× collection uses about 1.2 GB per day, plus the working database. Higher speeds accelerate storage growth. Actual size varies.

```sh
# Check published files while running
python3.12 -m rotor verify
# Flush an existing database while its server is stopped
python3.12 -m rotor archive
# Snapshot only the current dashboard cache and logs to a new directory
python3.12 -m rotor export --export data/inspection
```

## Databricks ingestion

The [development bundle](databricks.yml) provisions a dedicated Unity Catalog schema, a managed landing volume and an on-demand job. Only the notebook in `src/` syncs during deployment. Follow the [pilot and backfill guide](docs/databricks.md) to copy one complete publication, validate it, and then load the archive incrementally.

Preview the data locally with `.venv/bin/python scripts/upload_history.py pilot` or replace `pilot` with `full`. The script verifies the selected Parquet checksums. Transfer requires both `--upload` and an explicit `--profile`. The notebook checks file names, byte sizes and row counts. Keep original paths unchanged.

| Source directory | Row meaning | Key within a run |
| --- | --- | --- |
| `readings/` | First accepted measurements, equipment, city and delivery metadata | asset, tick |
| `batches/` | Raw JSON array, simulated delivery tick, arrival timestamp, seed, coverage and counts | batch_id |
| `exceptions/` | Invalid, duplicate and late raw packets with disposition | batch_id, exception_id |
| `events/` | Detector transitions and operator or automatic actions | id |
| `labels/` | Ground truth for incident starts, shutdowns, repairs and return to service | id |

Include `run_id` in every key. In readings, `tick` is simulated sensor time and `received_tick` is simulated delivery time. In batches and exceptions, `tick` represents delivery. In events and labels, it represents the transition. `event_time` is the simulated UTC timeline anchored when a run starts or is migrated. `received_at` is the actual UTC collection time where available. Use tick differences for simulated delays. Model version 2 records came from the previous simulation. Packet schema v2 is independent of simulator model versions 2, 3 and 4. Older samples keep their original model version when they arrive or publish after an upgrade.

Use `first_available_tick` from batches to flag incomplete historical windows. A missing row does not mean healthy operation. Rebuild minute aggregates from archived readings using `floor((tick-1)/60)`. The SQLite `asset_minutes` view covers only cached samples and can contain partial minutes. The pre-upgrade model recorded start and repair boundaries. Legacy stop transitions can be found in events.

To evaluate predictions, keep fault labels and control events out of features. Group labels by run, asset, start tick and group_id. Keep shared outages together in evaluation splits. For manual fault sensitivity checks, match each simulation-origin start to its repair using those keys, including starts before the observation window. Use only readings received by the prediction cutoff, then hold out later time ranges or entire runs. The simulator is synthetic and its rates and thresholds have no empirical calibration.

Run this Spark SQL check in the bundle schema after ingestion. Investigate duplicate keys and incomplete groups, especially the latest tick before delayed packets arrive.

```sql
SELECT run_id, tick, count(*) AS rows_received,
       count(DISTINCT asset) AS assets_received,
       max(received_tick - tick) AS max_delay_s
FROM bronze_readings
GROUP BY run_id, tick
HAVING count(*) <> 500 OR count(DISTINCT asset) <> 500
ORDER BY run_id, tick
```

## Simulation and detection

Each facility has local workload cycles, quiet shifts, ambient variation and occasional demand surges. Fixed site UTC offsets approximate time of day. The run seed determines equipment noise and scheduling. A stable service-age profile affects risk. Replaying a raw delivery uses its original values.

- Robots report vibration (mm/s RMS), joint temperature (°C), RPM, torque (N·m) and power (kW). Wear increases vibration and torque. A shared line overload stresses neighboring arms.
- Racks report CPU utilization (%), inlet and exhaust temperatures (°C), fan RPM and power (kW). Cooling faults can affect one rack or a row. Hot racks throttle. Both facility types can experience a shared power outage.
- Incidents vary in severity, duration and affected equipment. Protection trips on simulated mechanical or thermal conditions, or immediately on power loss. Some faults resolve before shutdown. Repairs involve inspection, cooling, gradual startup and stabilization. Restart state is persisted.
- The detector requires three consecutive readings at or above 4.5 or 7.1 mm/s for robots, or 30 or 37 °C for racks. Zero drive speed or power signals an immediate stop. A gap breaks the evidence streak and preserves an active alarm. Recovery requires three consecutive powered readings below the warning threshold by more than 0.3 units. Late packets populate history without rolling back live status.

### What changed in model v4

Each site can lose power even while machines have open faults or repairs. A power cut interrupts the entire site without taking ownership of the existing repairs. The dashboard shows when supply will return. The outage group includes `interrupted` and `already_off` markers for machines already in an incident. Those markers describe overlap and do not start another repair.

An automatic scheduling draw has a 1.8% chance of a site outage. When at least one machine is available, 4% of draws produce an abrupt robot drive trip or rack power-supply trip. Some temporary load changes can trigger a warning without a failure. Measure warning lead time separately for gradual failures and abrupt trips. The SQLite `model_epochs` table records the first tick generated by the new model. Existing Parquet files are immutable.

## Test locally

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m rotor demo
```

The demo uses a temporary in-memory store. The tests cover failures during publication and database commits, retries, late arrivals, shared incidents, gradual repairs, disk protection and the v2 migration.
