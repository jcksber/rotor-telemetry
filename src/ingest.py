# Databricks notebook source
"""On-demand load of one Rotor archive into its development schema."""
import hashlib
import json
import re

DATASETS = ("batches", "readings", "exceptions", "events", "labels")


def parameter(key):
    value = dbutils.widgets.get(key)
    if not re.fullmatch(r"[\w-]+", value):
        raise ValueError(f"Invalid {key}")
    return value


catalog, schema, volume = map(parameter, ("catalog", "schema", "volume"))
namespace = f"`{catalog}`.`{schema}`"
root = f"/Volumes/{catalog}/{schema}/{volume}/history"

# COMMAND ----------

# Check every source before issuing any Delta writes. The uploader writes the
# corresponding marker last, including when an earlier transfer was interrupted.
inventory = {}
for dataset in DATASETS:
    files = dbutils.fs.ls(f"{root}/{dataset}")
    if not files or any(
        not re.fullmatch(r"[0-9a-f]{32}-[0-9]{12}-[0-9]{12}\.parquet", f.name) for f in files
    ):
        raise ValueError(f"Empty or unexpected files in {dataset}")
    inventory[dataset] = sorted([f.name, f.size] for f in files)

digest = hashlib.sha256(json.dumps(inventory, sort_keys=True).encode()).hexdigest()
marker = f"{root}/ready-{digest}.json"
try:
    expected = json.loads(dbutils.fs.head(marker))
except Exception as exc:
    raise RuntimeError("Incomplete Rotor upload. Finish or retry the transfer before running.") from exc
if set(expected) != set(DATASETS) or any(type(n) is not int or n < 0 for n in expected.values()):
    raise ValueError("Invalid archive row counts")

# COMMAND ----------

# Restrict each command to the inventory just verified. COPY INTO accepts up to
# 1,000 files per statement and skips previously loaded paths on retries.
for dataset, entries in inventory.items():
    table = f"{namespace}.bronze_{dataset}"
    spark.sql(f"CREATE TABLE IF NOT EXISTS {table} USING DELTA")
    for offset in range(0, len(entries), 1000):
        names = ", ".join(f"'{name}'" for name, _ in entries[offset : offset + 1000])
        spark.sql(
            f"""COPY INTO {table} FROM '{root}/{dataset}/'
                FILEFORMAT = PARQUET FILES = ({names})
                COPY_OPTIONS ('mergeSchema' = 'true')"""
        ).collect()
    actual = spark.sql(f"SELECT count(*) FROM {table}").first()[0]
    if actual != expected[dataset]:
        raise ValueError(f"{dataset} has {actual:,} rows, expected {expected[dataset]:,}")
    print(f"{dataset} reconciled at {actual:,} rows")

# COMMAND ----------

# Keep legacy data in Bronze. Do not mix model versions or expose fault labels
# as predictors. Simulated time can run ahead of the collection clock.
spark.sql(
    f"""CREATE OR REPLACE VIEW {namespace}.silver_readings AS
        SELECT *, received_tick - tick AS delivery_delay_s, power = 0 AS is_stopped
        FROM {namespace}.bronze_readings WHERE model_version >= 3"""
)
spark.sql(
    f"""CREATE OR REPLACE VIEW {namespace}.gold_site_health AS
        SELECT run_id, model_version, city, equipment,
               count(*) AS observed_asset_seconds,
               sum(CASE WHEN is_stopped THEN 1 ELSE 0 END) AS stopped_asset_seconds,
               round(100.0 * avg(CASE WHEN is_stopped THEN 0 ELSE 1 END), 3) AS availability_pct,
               round(avg(power), 3) AS mean_asset_kw,
               max(delivery_delay_s) AS max_delivery_delay_s
        FROM {namespace}.silver_readings
        GROUP BY run_id, model_version, city, equipment"""
)
