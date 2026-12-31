# From local Rotor history to Databricks

The dev bundle in the repository root uses the `workspace` catalog, a per-user schema, a managed volume named `landing` and one serverless notebook job. There is no schedule. Deploying the bundle sends the notebook only. Running the job uses workspace compute. The original SQLite database and Parquet archive stay on the simulator computer.

## Pilot on a deployed workspace

From the repository root, set the authenticated CLI profile used for this deployment. The summary shows the job and schema links. For a fresh workspace [deploy the bundle first](#deploy-or-update-the-bundle).

```sh
export ROTOR_PROFILE='your-cli-profile'
databricks bundle summary -t dev -p "$ROTOR_PROFILE"
.venv/bin/python scripts/upload_history.py pilot
```

The preview runs locally. It selects the earliest committed publication after the legacy period that has files for all five datasets. In the original Rotor run this covers delivery ticks 4,810–4,842. To transfer just that publication and start the job, run the following when ready.

```sh
.venv/bin/python scripts/upload_history.py pilot --upload --profile "$ROTOR_PROFILE" &&
  databricks bundle run -t dev -p "$ROTOR_PROFILE" ingest
```

Check the notebook's five reconciled totals against the preview. The original pilot has 16,500 readings, 33 batches, 7 exception records, 8 events and 4 labels. In the Databricks SQL editor select the catalog and schema shown in the bundle summary, then run the following.

```sql
SELECT model_version, city, equipment, observed_asset_seconds, stopped_asset_seconds,
       availability_pct, mean_asset_kw, max_delivery_delay_s
FROM gold_site_health
ORDER BY model_version, city;

SELECT run_id, asset, tick, count(*) AS copies
FROM bronze_readings
GROUP BY run_id, asset, tick
HAVING count(*) > 1
LIMIT 20;
```

The original pilot should show five cities with 3,300 observations each and no duplicate keys. The pilot includes a historical manual fault on Detroit's BOT-048. Preserve the original rows and account for manual interventions when comparing sites. The repair started at tick 270,063 in the original run. The first v4 tick is 270,104. Cross-version comparisons should include `model_version` and `run_id`.

## Backfill and incremental loads

For the latest deliveries, use **Pipeline → Archive now** and wait for publication to finish. The uploader takes a snapshot of committed publications. Any later deliveries are included on a subsequent transfer. Use one local archive per development volume. Run one transfer and job at a time.

```sh
.venv/bin/python scripts/upload_history.py full --upload --profile "$ROTOR_PROFILE" &&
  databricks bundle run -t dev -p "$ROTOR_PROFILE" ingest
```

Reuse this command for later deliveries. The complete archive includes the pilot at the same paths. The [CLI file copy](https://docs.databricks.com/aws/en/dev-tools/cli/reference/fs-commands) leaves existing files in place. [COPY INTO](https://docs.databricks.com/aws/en/sql/language-manual/delta-copy-into) skips previously loaded files for each target table. A new pilot transfer cannot shrink a volume that already contains the full archive.

- The uploader checks SHA-256 against SQLite locally. It temporarily hard-links the selected files under `data/`, copies them to `/Volumes/<catalog>/<schema>/landing/history/<dataset>/` and publishes a small readiness file last. The readiness filename encodes a digest of sorted file paths and byte sizes. The file holds expected row totals.
- The notebook checks the inventory before issuing writes. Each `bronze_*` Delta table retains its original columns and all model versions. The notebook reconciles all five total row counts against the readiness file, then defines two views.
- `silver_readings` includes model v3 and later, simulated delivery delay and a stopped flag. `gold_site_health` aggregates observed asset-seconds by run, model version, city and equipment. A tick with 100 stopped assets adds 100 stopped asset-seconds. Missing readings are excluded from the denominator. Labels remain separate.
- If a transfer fails, retry the same upload, then run the job after it succeeds. Each table commits independently. Until the job succeeds, different tables can reflect different publications. For a row mismatch, compare the preview, job output and landing inventory before changing anything. Renaming files, replacing files in place or using forced reloads can invalidate incremental results.

## Deploy or update the bundle

Use the Databricks CLI (tested with 1.15.0), an authenticated profile for the host in `databricks.yml`, Unity Catalog privileges to create a schema and its objects, and access to serverless jobs. To adapt the project to another workspace, change the host in the dev target and select a matching profile. Keep credentials in the CLI configuration outside Git.

```sh
databricks bundle validate --strict -t dev -p "$ROTOR_PROFILE"
databricks bundle plan -t dev -p "$ROTOR_PROFILE"
databricks bundle deploy -t dev -p "$ROTOR_PROFILE"
databricks bundle summary -t dev -p "$ROTOR_PROFILE"
```

The schema and volume have destruction protection in the bundle. Deployment does not start the job. The first successful run creates the tables and views. Keep an independent backup of the database and its matching history directory.
