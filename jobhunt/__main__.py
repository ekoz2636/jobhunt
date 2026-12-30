import argparse
import datetime
import sys
import tomllib
from pathlib import Path

from jobhunt import export, pipeline, shadow
from jobhunt.config import Config, load
from jobhunt.filters import SettingsError
from jobhunt.store import Store

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config.toml"


def _non_negative(text: str) -> int:
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("the number cannot be negative")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="jobhunt")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="one pass: download, judge, export")
    run.add_argument("--no-notify", action="store_true")
    run.add_argument("--max-batches", type=_non_negative)
    export_cmd = sub.add_parser("export", help="rebuild the page from the database")
    rules_cmd = sub.add_parser("rules", help="what the rules on trial would have dropped, checked against the model")
    for p in (run, export_cmd, rules_cmd):
        p.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
        p.add_argument("--filters", type=Path, help="default: filters.toml next to the config")
    return parser


def _load_config(path: Path, filters: Path | None, out) -> Config | None:
    try:
        return load(path, filters)
    except SettingsError as exc:
        print(pipeline.clean(exc), file=out)
    except FileNotFoundError:
        print(f"Settings file not found: {path}", file=out)
    except (OSError, tomllib.TOMLDecodeError, KeyError, ValueError):
        print(f"Cannot read the settings file: {path}", file=out)
    return None


def _export(cfg: Config, out) -> int:
    try:
        with pipeline.run_lock(cfg):
            store = Store(cfg.db_path)
            try:
                now = datetime.datetime.now().replace(microsecond=0)
                export.export(store, cfg, now, queued=len(store.ready()))
            finally:
                store.close()
    except pipeline.AlreadyRunning:
        print("Another run is in progress", file=out)
        return 0
    except Exception as exc:
        print(f"Export: error: {pipeline.describe_error(exc)}", file=out)
        return 1
    print(cfg.out_dir / "vacancies.html", file=out)
    return 0


def _rules(cfg: Config, out) -> int:
    store = Store(cfg.db_path)
    try:
        print(shadow.report(store.judged(), store.ready(), cfg.drop_rules), file=out)
    finally:
        store.close()
    return 0


def _run(cfg: Config, args, out, run_kw: dict) -> int:
    try:
        summary = pipeline.run_locked(cfg, max_batches=args.max_batches, **run_kw)
    except pipeline.AlreadyRunning:
        print("Another run is in progress", file=out)
        return 0
    print(pipeline.format_summary(summary, cfg), file=out)
    pipeline.notify(summary.exported, cfg.out_dir / "vacancies.html", not args.no_notify,
                    problems=pipeline.notification_problems(summary, cfg))
    return 0


def main(argv: list[str] | None = None, out=None, **run_kw) -> int:
    """`run_kw` (http, runner, now, sources) is passed to the pipeline; used by tests."""
    out = out or sys.stdout
    args = _parser().parse_args(argv)
    cfg = _load_config(args.config, args.filters, out)
    if cfg is None:
        return 2
    if args.command == "export":
        return _export(cfg, out)
    if args.command == "rules":
        return _rules(cfg, out)
    return _run(cfg, args, out, run_kw)


if __name__ == "__main__":
    sys.exit(main())
