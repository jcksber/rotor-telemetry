"""Durable delivery log and immutable, typed Parquet publications.

The live writer may prune a batch only after its publication commits. A pending
range is frozen before I/O, so a restart uses the same inputs and filenames.
"""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import uuid

from .simulator import SITES, PER_SITE

INTERVAL = 300
MODEL = 4


def migrate(db, seed):
    """Upgrade a v2 store in place, recovering delivery IDs from the raw JSON."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        if "batch_id" not in {r[1] for r in db.execute("PRAGMA table_info(readings)")}:
            db.execute("ALTER TABLE readings ADD COLUMN batch_id INTEGER")
            db.execute("ALTER TABLE batches ADD COLUMN received_us INTEGER")
            db.execute("ALTER TABLE current ADD COLUMN clear_run INTEGER NOT NULL DEFAULT 0")
            # The first successful insert wins, including on replay. Legacy packets
            # that no longer have a matching raw batch retain null delivery metadata.
            db.execute(
                """WITH arrivals AS MATERIALIZED (
                SELECT j.value ->> 'asset' asset, j.value ->> 'tick' tick, MIN(b.id) bid
                FROM batches b, json_each(b.payload) j
                JOIN readings r ON r.asset=j.value ->> 'asset' AND r.tick=j.value ->> 'tick'
                    AND r.temperature=j.value ->> 'temperature'
                GROUP BY 1,2)
                UPDATE readings SET batch_id=a.bid FROM arrivals a
                WHERE readings.asset=a.asset AND readings.tick=a.tick"""
            )
        db.execute("CREATE INDEX IF NOT EXISTS reading_batch ON readings(batch_id)")
        if not db.execute("SELECT 1 FROM run").fetchone():
            first, last = db.execute("SELECT min(tick),max(tick) FROM batches").fetchone()
            epoch = (int(time.time()) - (last or 0)) * 1_000_000
            db.execute(
                "INSERT INTO run VALUES (1,?,?,?,?,?,0)",
                (uuid.uuid4().hex, seed, epoch, first or 1, last or 0),
            )
            # Retain every historical episode, even those outside the old cache.
            for a, start, end in db.execute("SELECT * FROM faults ORDER BY start"):
                cause = "cooling" if SITES[(a - 1) // PER_SITE]["equipment"] == "rack" else "bearing"
                for t, phase in ((start, "start"), (end, "repair")):
                    if t is None:
                        continue
                    event = db.execute(
                        """SELECT kind FROM events WHERE asset=? AND tick=?
                        AND kind IN ('simulation','automatic')""",
                        (a, t),
                    ).fetchone()
                    origin = event[0] if event else "unknown"
                    db.execute(
                        """INSERT INTO labels(asset,tick,start,phase,cause,origin,group_id)
                                  VALUES(?,?,?,?,?,?,?)""",
                        (a, t, start, phase, cause, origin, f"{start}-{a}"),
                    )
        # A staged v3 batch may be recovered by v4. Its samples are still v3.
        db.execute(
            """INSERT OR IGNORE INTO model_epochs(version,first_tick)
                      SELECT ?, coalesce(max(tick),0)+1 FROM batches""",
            (MODEL,),
        )
        db.execute("PRAGMA user_version=3")
    return db.execute("SELECT * FROM run").fetchone()


def progress(db):
    row = db.execute(
        "SELECT * FROM publications WHERE files IS NOT NULL ORDER BY first_batch DESC LIMIT 1"
    ).fetchone()
    return (
        (row["last_batch"], row["through_tick"], row["last_event"], row["last_label"])
        if row
        else (0, 0, 0, 0)
    )


def reserve(db):
    # Serialize only high-water mark selection with the live writer. The next
    # batch may already be staged but its transitions may still be pending.
    with db:
        db.execute("BEGIN IMMEDIATE")
        prev = progress(db)
        pending = db.execute("SELECT * FROM publications WHERE files IS NULL").fetchone()
        if not pending:
            if db.execute("SELECT 1 FROM batches WHERE on_time IS NULL LIMIT 1").fetchone():
                return
            first, last, tick = db.execute(
                "SELECT min(id),max(id),max(tick) FROM batches WHERE id>?", (prev[0],)
            ).fetchone()
            if first is None:
                return

            def high(table):
                return db.execute(
                    f"SELECT coalesce(max(id),0) FROM {table} WHERE tick<=?", (tick,)
                ).fetchone()[0]

            db.execute(
                "INSERT INTO publications VALUES(?,?,?,?,?,NULL)",
                (first, last, tick, high("events"), high("labels")),
            )
            pending = db.execute("SELECT * FROM publications WHERE files IS NULL").fetchone()
        return prev, pending


def datasets(pa, db, prev, batch):
    integer, number, text, stamp = pa.int64(), pa.float64(), pa.string(), pa.timestamp("us", tz="UTC")
    run = db.execute("SELECT * FROM run").fetchone()
    epochs = db.execute("SELECT first_tick,version FROM model_epochs ORDER BY version DESC").fetchall()

    def model_at(tick):
        if tick <= run["legacy_through"]:
            return 2
        return next((v for first, v in epochs if tick >= first), 3)

    base = dict(run_id=text, model_version=integer, tick=integer, event_time=stamp)
    entity = dict(asset=integer, city=text, equipment=text)
    delivery = dict(batch_id=integer, received_tick=integer, received_at=stamp)
    lo, hi = batch["first_batch"], batch["last_batch"]

    def records(sql, args, fields, asset=False):
        schema = pa.schema({**base, **(entity if asset else {}), **fields})
        cursor = db.execute(sql, args)

        def chunks():
            while rows := cursor.fetchmany(16384):
                arrays = dict(zip([c[0] for c in cursor.description], zip(*rows)))
                times = arrays["tick"]
                versions = {t: model_at(t) for t in set(times)}
                arrays["model_version"] = [versions[t] for t in times]
                if "first_available_tick" in fields:
                    arrays["first_available_tick"] = [run["first_tick"]] * len(times)
                    arrays["seed"] = [run["seed"]] * len(times)
                arrays["run_id"] = [run["run_id"]] * len(times)
                arrays["event_time"] = [run["epoch_us"] + t * 1_000_000 for t in times]
                if asset:
                    sites = [SITES[(a - 1) // PER_SITE] for a in arrays["asset"]]
                    arrays["city"] = [s["city"] for s in sites]
                    arrays["equipment"] = [s["equipment"] for s in sites]
                yield pa.Table.from_arrays(
                    [pa.array(arrays[f.name], type=f.type) for f in schema], schema=schema
                )

        return schema, chunks()

    yield "batches", records(
        """SELECT id batch_id,tick,received_us received_at,payload,on_time,
                         late,invalid,duplicates FROM batches WHERE id BETWEEN ? AND ? ORDER BY id""",
        (lo, hi),
        dict(
            batch_id=integer,
            received_at=stamp,
            payload=text,
            on_time=integer,
            late=integer,
            invalid=integer,
            duplicates=integer,
            first_available_tick=integer,
            seed=integer,
        ),
    )
    sensors = {
        c[1]: number if c[2] == "REAL" else integer
        for c in db.execute("PRAGMA table_info(readings)")
        if c[1] not in ("tick", "asset", "equipment", "batch_id")
    }
    orphan = " OR r.batch_id IS NULL" if not prev[0] else ""
    yield "readings", records(
        f"""SELECT r.*,b.tick received_tick,b.received_us received_at
                    FROM readings r LEFT JOIN batches b ON b.id=r.batch_id
                    WHERE r.batch_id BETWEEN ? AND ? {orphan} ORDER BY r.batch_id,r.asset,r.tick""",
        (lo, hi),
        {**delivery, **sensors},
        True,
    )
    yield "exceptions", records(
        """SELECT e.rowid exception_id,e.batch batch_id,b.tick,
                    b.received_us received_at,e.reason,e.detail,e.payload
                    FROM exceptions e JOIN batches b ON b.id=e.batch
                    WHERE e.batch BETWEEN ? AND ? ORDER BY e.rowid""",
        (lo, hi),
        dict(
            exception_id=integer,
            batch_id=integer,
            received_at=stamp,
            reason=text,
            detail=text,
            payload=text,
        ),
    )
    yield "events", records(
        """SELECT * FROM events WHERE id>? AND id<=? ORDER BY id""",
        (prev[2], batch["last_event"]),
        dict(id=integer, kind=text, message=text),
        True,
    )
    yield "labels", records(
        "SELECT * FROM labels WHERE id>? AND id<=? ORDER BY id",
        (prev[3], batch["last_label"]),
        dict(
            id=integer,
            start=integer,
            phase=text,
            cause=text,
            origin=text,
            group_id=text,
            severity=number,
            ramp_seconds=integer,
        ),
        True,
    )


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def publish(pq, base, dataset, name, schema, chunks):
    folder = base / dataset
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / name
    count = 0
    # Staging outside the ingestion tree prevents readers observing partial files.
    with tempfile.NamedTemporaryFile(dir=base.parent) as tmp:
        with pq.ParquetWriter(
            tmp.name,
            schema,
            compression="zstd",
            compression_level=5,
            write_statistics=True,
            write_page_checksum=True,
        ) as writer:
            for chunk in chunks:
                writer.write_table(chunk)
                count += len(chunk)
        if not count:
            return
        os.fsync(tmp.fileno())
        staged = Path(tmp.name)
        meta = pq.ParquetFile(staged, page_checksum_verification=True)
        if meta.metadata.num_rows != count or meta.schema_arrow != schema:
            raise IOError(f"Invalid Parquet file for {dataset}")
        # Decode pages before acknowledging delivery, including the JSON payload.
        for _ in meta.iter_batches(batch_size=8192):
            pass
        checksum = digest(staged)
        try:
            os.link(staged, target)
        except FileExistsError:
            if digest(target) != checksum:
                raise IOError(f"Archive conflict at {target}. Existing file left intact.")
        fd = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return dict(rows=count, bytes=target.stat().st_size, sha256=checksum, path=f"{dataset}/{name}")


def flush(db, base):
    """Commit a single immutable publication. Repeating a partial write is safe."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    reserved = reserve(db)
    if not reserved:
        return False
    prev, batch = reserved
    run, legacy = db.execute("SELECT run_id,legacy_through FROM run").fetchone()
    name = f"{run}-{batch['first_batch']:012}-{batch['last_batch']:012}.parquet"
    # Reconcile the new model's accepted rows with the raw delivery ledger.
    # v2 trimmed by event time, so its first delayed delivery may predate the cache.
    low, high = batch["first_batch"], batch["last_batch"]
    if prev[1] >= legacy:
        accepted, rejected = db.execute(
            """SELECT sum(on_time+late),sum(duplicates+invalid+late)
               FROM batches WHERE id BETWEEN ? AND ?""",
            (low, high),
        ).fetchone()
        found = db.execute(
            "SELECT count(*) FROM readings WHERE batch_id BETWEEN ? AND ?", (low, high)
        ).fetchone()[0]
        issues = db.execute(
            "SELECT count(*) FROM exceptions WHERE batch BETWEEN ? AND ?", (low, high)
        ).fetchone()[0]
        if (accepted, rejected) != (found, issues):
            raise IOError(f"Delivery totals do not reconcile for batches {low}–{high}")
    files = {}
    for dataset, (schema, chunks) in datasets(pa, db, prev, batch):
        result = publish(pq, base, dataset, name, schema, chunks)
        if result:
            files[dataset] = result
    with db:
        db.execute(
            "UPDATE publications SET files=? WHERE first_batch=? AND files IS NULL",
            (json.dumps(files), batch["first_batch"]),
        )
    return True


def verify(db, base):
    checked = 0
    for row in db.execute("SELECT files FROM publications WHERE files IS NOT NULL"):
        for meta in json.loads(row[0]).values():
            path = base / meta["path"]
            if digest(path) != meta["sha256"]:
                raise IOError(f"Archive integrity check failed for {path}")
            checked += 1
    return checked


class Archiver:
    """Publish off the request path, using a separate SQLite connection."""

    def __init__(self, store):
        self.store = store
        self.job = None
        self.error = None

    @property
    def busy(self):
        return self.job is not None and self.job.is_alive()

    def _run(self):
        from contextlib import closing

        try:
            with closing(sqlite3.connect(self.store.path, timeout=15)) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA synchronous=FULL")
                flush(db, self.store.archive)
        except Exception as exc:
            self.error = str(exc)
            print(f"Archive pending in SQLite. {exc}", flush=True)

    def request(self, force=False):
        import threading

        if not self.store.path or self.busy or (self.error and not force):
            return
        self.error = None
        self.job = threading.Thread(target=self._run, name="parquet")
        self.job.start()

    def finish(self):
        if self.job:
            self.job.join()
        if self.store.path and not self.error:
            while flush(self.store.db, self.store.archive):
                pass


def summary(store):
    db = store.db
    last, through, _, _ = progress(db)
    archived = db.execute(
        """SELECT coalesce(sum(files ->> '$.readings.rows'),0)
                         FROM publications WHERE files IS NOT NULL"""
    ).fetchone()[0]
    size = db.execute(
        """SELECT coalesce(sum(value ->> 'bytes'),0)
                         FROM publications,json_each(files) WHERE files IS NOT NULL"""
    ).fetchone()[0]
    pending = db.execute(
        "SELECT coalesce(sum(on_time+late),0) FROM batches WHERE id>?", (last,)
    ).fetchone()[0]
    backlog = db.execute("SELECT count(*) FROM batches WHERE id>?", (last,)).fetchone()[0]
    return dict(
        backlog=backlog,
        runId=store.run["run_id"],
        first=store.run["first_tick"],
        through=through,
        rows=archived,
        pending=pending,
        bytes=size,
        interval=INTERVAL,
    )
