import argparse
from contextlib import closing
import importlib.util
import os
import signal
import sqlite3
import sys
from pathlib import Path
from time import perf_counter

from . import history
from .pipeline import Pipeline
from .server import serve


def demo(store):
    started = perf_counter()
    for _ in range(90):
        store.advance()
    store.control(42, True)
    store.control(142, True)
    for _ in range(130):
        store.advance()
    db = store.db
    for asset, name in [(42, "BOT-042 · Detroit"), (142, "RACK-142 · Chicago")]:
        print(name)
        ticks = {}
        for row in db.execute(
            "SELECT tick,kind,message FROM events WHERE asset=? ORDER BY id", (asset,)
        ):
            print(f"{row[0]:>3}s  {row[1]:<12} {row[2]}")
            ticks.setdefault(row["kind"], row["tick"])
        if "stopped" in ticks and "warning" in ticks:
            print(f"Warning lead time · {ticks['stopped'] - ticks['warning']} simulated seconds")
    count = db.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
    print(f"{count:,} unique readings in {perf_counter()-started:.2f}s")
    store.replay()
    print(
        f"Replayed last batch · {db.execute('SELECT COUNT(*) FROM readings').fetchone()[0]:,} unique readings"
    )


def require_arrow():
    if importlib.util.find_spec("pyarrow") is not None:
        return
    # Keep the original launch command working for an installed local environment.
    venv = Path(__file__).resolve().parents[1] / ".venv"
    python = venv / "bin" / "python"
    if python.is_file() and Path(sys.prefix) != venv:
        os.execv(python, [str(python), "-m", "rotor", *sys.argv[1:]])
    raise SystemExit(
        "Install PyArrow first with uv venv --python 3.12 && uv pip install -r requirements.txt"
    )


def main():
    parser = argparse.ArgumentParser(description="Rotor / local industrial telemetry lab")
    parser.add_argument(
        "command", nargs="?", choices=("serve", "demo", "export", "archive", "verify"), default="serve"
    )
    parser.add_argument("--paused", action="store_true", help="Open the dashboard with the clock paused")
    parser.add_argument("--port", default=8765, type=int)
    parser.add_argument("--database", type=Path, default=Path("data/fleet.sqlite3"))
    parser.add_argument("--seed", type=int, help="Random seed for a new database")
    parser.add_argument(
        "--unattended",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Keep collecting when the browser is closed",
    )
    parser.add_argument("--export", type=Path, help="New directory for a dashboard cache snapshot")
    args = parser.parse_args()
    if args.command in ("export", "archive", "verify") and not args.database.is_file():
        parser.error("Choose an existing database")
    if args.command == "export" and not args.export:
        parser.error("export needs a new --export folder")
    if args.command not in ("demo", "export") and args.export:
        parser.error("Use demo or export with --export")
    if args.export and args.export.exists():
        parser.error("Export destination already exists")
    if args.command == "serve":
        args.database.parent.mkdir(parents=True, exist_ok=True)
    if args.command in ("serve", "archive") or args.export:
        require_arrow()
    if args.command in ("serve", "archive") and os.name == "posix":
        import fcntl

        # Keep one simulation writer per database, even on different HTTP ports.
        writer_lock = Path(str(args.database.resolve()) + ".lock").open("a")
        try:
            fcntl.flock(writer_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error("This database is in use. Use Archive now on its Pipeline tab.")
    if args.command in ("export", "verify"):
        source = sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)
    else:
        if args.command == "demo" and args.seed is None:
            args.seed = 42
        store = Pipeline(":memory:" if args.command == "demo" else args.database, seed=args.seed)
        source = store.db
    with closing(source):
        if args.command == "serve":
            signal.signal(signal.SIGTERM, signal.default_int_handler)
            serve(store, args.port, args.unattended, paused=args.paused)
        elif args.command == "archive":
            while history.flush(source, store.archive):
                pass
            print(history.summary(store))
        elif args.command == "verify":
            print(
                history.verify(source, args.database.resolve().parent / "history"),
                "Parquet files verified",
            )
        elif args.command == "demo":
            demo(store)
        if args.export:
            from .export import snapshot

            snapshot(source, args.export)
            print(f"Parquet snapshot written to {args.export}")


if __name__ == "__main__":
    main()
