"""Optional, read-only snapshot for a lakehouse or a notebook."""

from pathlib import Path
import sqlite3

from .simulator import SITES, PER_SITE


def snapshot(source, destination):
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise SystemExit("Run with uv run --with pyarrow python -m rotor ... to export") from exc

    if source.execute("PRAGMA user_version").fetchone()[0] not in (2,3):
        raise ValueError("Expected a version 2 or 3 fleet database")
    # Each partition has one equipment type. Give all-null sensor columns explicit types.
    sensors = {column[1]: pa.float64() if column[2] == "REAL" else pa.int64()
               for column in source.execute("PRAGMA table_info(readings)") if column[1] != "equipment"}
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    db = sqlite3.connect(":memory:")
    source.backup(db)

    def write(query, name, parameters=()):
        result = db.execute(query, parameters)
        names = [field[0] for field in result.description]
        writer = None
        try:
            while rows := result.fetchmany(10000):
                columns = dict(zip(names, zip(*rows)))
                table = pa.table({key: pa.array(values, type=sensors.get(key))
                                  for key, values in columns.items()})
                if writer is None:
                    (destination / name).parent.mkdir(parents=True, exist_ok=True)
                    writer = pq.ParquetWriter(destination / name, table.schema)
                writer.write_table(table)
        finally:
            if writer:
                writer.close()

    try:
        for index, site in enumerate(SITES):
            start = index * PER_SITE + 1
            write("SELECT * FROM readings WHERE asset BETWEEN ? AND ? ORDER BY asset,tick",
                  f"readings/city={site['city']}/part-000.parquet", (start, start + PER_SITE - 1))
        for table in ("asset_minutes", "events", "exceptions"):
            write(f"SELECT * FROM {table}", f"{table}.parquet")
    finally:
        db.close()
