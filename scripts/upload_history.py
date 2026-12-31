"""Preview or upload committed Rotor publications into the deployed dev volume."""

import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DATASETS = ("batches", "readings", "exceptions", "events", "labels")


def snapshot(data, scope):
    """Read the committed ledger in one query. Never glob partial publications."""
    db = (data / "fleet.sqlite3").resolve().as_uri() + "?mode=ro"
    files = {key: {} for key in DATASETS}
    with closing(sqlite3.connect(db, uri=True)) as conn:
        for run, legacy, first, last, tick, raw in conn.execute(
            """SELECT run_id, legacy_through, first_batch, last_batch, through_tick, files
               FROM publications CROSS JOIN run WHERE files IS NOT NULL ORDER BY first_batch"""
        ):
            publication = json.loads(raw)
            if scope == "pilot" and (tick <= legacy or publication.keys() != files.keys()):
                continue
            if not re.fullmatch("[0-9a-f]{32}", run):
                raise ValueError("Unexpected Rotor run ID")
            name = f"{run}-{first:012d}-{last:012d}.parquet"
            for key, meta in publication.items():
                if key not in files or meta["path"] != f"{key}/{name}" or name in files[key]:
                    raise ValueError(f"Unexpected publication path {meta['path']}")
                files[key][name] = meta
            if scope == "pilot":
                break
    if not all(files.values()):
        raise ValueError("Archive more deliveries until all five datasets are available.")
    return files


def verify_snapshot(data, files):
    inventory, counts = {}, {}
    for key, group in files.items():
        inventory[key] = []
        counts[key] = 0
        for name, meta in sorted(group.items()):
            path = data / "history" / key / name
            with path.open("rb") as stream:
                checksum = hashlib.file_digest(stream, "sha256").hexdigest()
            if checksum != meta["sha256"] or path.stat().st_size != meta["bytes"]:
                raise ValueError(f"Archive mismatch at {path}")
            inventory[key].append([name, meta["bytes"]])
            counts[key] += meta["rows"]
        print(f"{key:12} {len(group):5,} files  {counts[key]:12,} rows")
    digest = hashlib.sha256(json.dumps(inventory, sort_keys=True).encode()).hexdigest()
    return digest, counts


def upload(data, files, digest, counts, profile):
    def cli(*args, capture=False):
        return subprocess.run(
            ["databricks", *args, "--profile", profile],
            cwd=ROOT,
            check=True,
            text=True,
            stdout=subprocess.PIPE if capture else None,
        ).stdout

    bundle = json.loads(cli("bundle", "summary", "-t", "dev", "-o", "json", capture=True))
    volume = bundle["resources"]["volumes"]["landing"]
    path = volume["volume_path"]
    if not volume.get("id") or not re.fullmatch(r"/Volumes/[\w-]+/[\w-]+/landing", path):
        raise ValueError("Deploy and verify the Rotor dev volume first.")
    target = f"dbfs:{path}/history"
    print(f"Uploading to {bundle['workspace']['host']} {target}", flush=True)
    # Links pin the exact snapshot without making a second copy of the archive.
    with tempfile.TemporaryDirectory(dir=data, prefix=".upload-") as stage:
        folder = Path(stage) / "history"
        for key, group in files.items():
            (folder / key).mkdir(parents=True)
            for name in group:
                os.link(data / "history" / key / name, folder / key / name)
        cli("fs", "cp", str(folder), target, "--recursive")
        # Only an inventory matching this immutable marker can be ingested.
        marker = Path(stage) / f"ready-{digest}.json"
        marker.write_text(json.dumps(counts))
        cli("fs", "cp", str(marker), f"{target}/{marker.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scope", choices=("pilot", "full"))
    parser.add_argument("--profile", help="Databricks CLI profile for the dev deployment")
    parser.add_argument("--upload", action="store_true", help="Send files to the dev volume")
    args = parser.parse_args()
    if args.upload and not args.profile:
        parser.error("--upload requires --profile")
    data = ROOT / "data"
    files = snapshot(data, args.scope)
    digest, counts = verify_snapshot(data, files)
    if args.upload:
        upload(data, files, digest, counts, args.profile)
    else:
        print("Local verification complete. No files uploaded.")


if __name__ == "__main__":
    main()
