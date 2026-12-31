"""Local contract tests. No Databricks credentials, network or Spark runtime required."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from rotor import history
from rotor.pipeline import Pipeline
from scripts import upload_history as transfer

NOTEBOOK = Path(__file__).resolve().parents[1] / "src" / "ingest.py"


class DatabricksTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        pipeline = Pipeline(self.data / "fleet.sqlite3", seed=42)
        self.addCleanup(pipeline.db.close)
        pipeline.control(1, True)
        pipeline.advance()
        pipeline.replay()
        history.flush(pipeline.db, pipeline.archive)
        pipeline.advance()
        history.flush(pipeline.db, pipeline.archive)
        pipeline.advance()
        history.reserve(pipeline.db)  # no files until the writer commits this range
        self.files = transfer.snapshot(self.data, "pilot")
        with redirect_stdout(StringIO()):
            self.digest, self.counts = transfer.verify_snapshot(self.data, self.files)

    def test_pilot_full_and_checksum_failure(self):
        self.assertEqual(len(self.files["batches"]), 1)
        full = transfer.snapshot(self.data, "full")
        self.assertEqual(len(full["batches"]), 2)
        self.assertLessEqual(self.files["readings"].keys(), full["readings"].keys())
        bad = next((self.data / "history" / "readings").glob("*.parquet"))
        bad.write_bytes(b"damaged")
        with self.assertRaisesRegex(ValueError, "Archive mismatch"), redirect_stdout(StringIO()):
            transfer.verify_snapshot(self.data, full)

    def test_copy_uses_only_committed_files_then_writes_marker(self):
        volume = {"id": "workspace.dev.landing", "volume_path": "/Volumes/workspace/dev/landing"}
        calls = []

        def cli(cmd, **kwargs):
            self.assertEqual(cmd[-2:], ["--profile", "test"])
            self.assertNotIn("--overwrite", cmd)
            if cmd[1] == "bundle":
                return SimpleNamespace(
                    stdout=json.dumps(
                        {"resources": {"volumes": {"landing": volume}}, "workspace": {"host": "test"},}
                    )
                )
            source = Path(cmd[3])
            if source.is_dir():
                self.assertEqual(
                    {p.relative_to(source).as_posix() for p in source.rglob("*") if p.is_file()},
                    {m["path"] for group in self.files.values() for m in group.values()},
                )
            else:
                self.assertEqual(json.loads(source.read_text()), self.counts)
            calls.append(cmd[4])
            return SimpleNamespace(stdout=None)

        with patch.object(transfer.subprocess, "run", side_effect=cli), redirect_stdout(StringIO()):
            transfer.upload(self.data, self.files, self.digest, self.counts, "test")
        root = "dbfs:/Volumes/workspace/dev/landing/history"
        self.assertEqual(calls, [root, f"{root}/ready-{self.digest}.json"])
        self.assertFalse(list(self.data.glob(".upload-*")))

    def notebook(self, spark, files):
        widgets = {"catalog": "workspace", "schema": "dev", "volume": "landing"}
        fs = Mock()
        fs.ls.side_effect = lambda path: [
            SimpleNamespace(name=name, size=m["bytes"]) for name, m in files[Path(path).name].items()
        ]
        ready = f"/Volumes/workspace/dev/landing/history/ready-{self.digest}.json"
        fs.head.side_effect = {ready: json.dumps(self.counts)}.__getitem__
        with redirect_stdout(StringIO()):
            runpy.run_path(
                str(NOTEBOOK),
                init_globals={"dbutils": SimpleNamespace(widgets=widgets, fs=fs), "spark": spark,},
            )

    def test_incomplete_transfer_stops_before_writes(self):
        spark = Mock()
        with self.assertRaisesRegex(RuntimeError, "Incomplete Rotor upload"):
            self.notebook(spark, transfer.snapshot(self.data, "full"))
        spark.sql.assert_not_called()

    def test_reconciles_all_sources_before_views(self):
        spark = Mock()
        spark.sql.return_value.first.side_effect = [(count,) for count in self.counts.values()]
        self.notebook(spark, self.files)
        queries = [args[0] for args, _ in spark.sql.call_args_list]
        copies = [q for q in queries if q.startswith("COPY INTO")]
        self.assertEqual(len(copies), 5)
        for dataset, query in zip(self.files, copies):
            self.assertIn(f"bronze_{dataset}", query)
            self.assertIn(next(iter(self.files[dataset])), query)
        self.assertIn("silver_readings", queries[-2])
        self.assertIn("gold_site_health", queries[-1])

    def test_wrong_count_fails_run(self):
        spark = Mock()
        spark.sql.return_value.first.return_value = (-1,)
        with self.assertRaisesRegex(ValueError, "expected"):
            self.notebook(spark, self.files)
