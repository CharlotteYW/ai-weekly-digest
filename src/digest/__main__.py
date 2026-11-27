"""Command line entry point: python -m digest <command>."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import load_config


def _cmd_run(args) -> int:
    from .http import make_client
    from .llm import AnthropicLLM
    from .pipeline import run

    config = load_config(args.config)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        msg = "ANTHROPIC_API_KEY is not set; nothing to do. Add it as a repository secret to enable runs."
        print(f"::warning::{msg}" if os.environ.get("GITHUB_ACTIONS") else msg)
        return 0
    with make_client() as client:
        result = run(
            config,
            llm=AnthropicLLM(),
            client=client,
            now_utc=datetime.now(timezone.utc),
            state_dir=Path(args.state),
            digests_dir=Path(args.digests),
            preview_dir=Path(args.preview),
            dry_run=args.dry_run,
            force=args.force,
            respect_schedule=args.respect_schedule,
        )
    print(f"[{result.status}] {result.message}")
    if result.archive_path:
        print(f"archive: {result.archive_path}")
    if result.digest:
        for k, v in result.digest.stats.items():
            print(f"  {k}: {v}")
    return 0


def _cmd_check_sources(args) -> int:
    from .collectors import collect_source, truncation_warning
    from .http import make_client

    config = load_config(args.config)
    until = datetime.now(timezone.utc)
    since = until - timedelta(days=args.days)
    failures = 0
    warnings: list[str] = []
    print(f"Items published in the last {args.days} days (kept after filters / before filters):")
    with make_client() as client:
        for source in config.sources:
            if not source.enabled:
                print(f"  -    {source.id:24s} disabled")
                continue
            seen: dict[str, list[str]] = {}
            # pretend a previous run happened so html_index sources report undated posts too
            if source.type == "html_index":
                seen[source.id] = []
            info: dict = {}
            try:
                got = collect_source(source, config, client, since, until, seen, info)
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"  FAIL {source.id:24s} {type(exc).__name__}: {exc}")
                continue
            latest = max((a.published for a in got if a.published), default=None)
            before = info.get("in_window")
            count = f"{len(got):3d}" + (f" / {before:3d}" if before is not None else "      ")
            print(f"  ok   {source.id:24s} {count}" + (f"   latest {latest:%Y-%m-%d}" if latest else ""))
            warning = truncation_warning(source, info)
            if warning:
                warnings.append(warning)
    for w in warnings:
        print(f"  WARNING {w}")
    print(f"{failures} failing source(s), {len(warnings)} warning(s)")
    return 1 if failures else 0


def _cmd_cron(args) -> int:
    from .schedule import cron_lines

    config = load_config(args.config)
    d = config.delivery
    print(f"# {d.weekday} {d.time} {d.timezone} (standard and daylight time)")
    for line in cron_lines(d):
        print(f'    - cron: "{line}"')
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m digest", description="AI Weekly Digest")
    parser.add_argument("--config", default="config", help="config directory")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="build (and send) this week's digest")
    p_run.add_argument("--dry-run", action="store_true", help="build a preview only: no email, no state changes")
    p_run.add_argument("--force", action="store_true", help="rebuild even if today's digest exists")
    p_run.add_argument("--respect-schedule", action="store_true", help="exit unless it is the configured time")
    p_run.add_argument("--state", default="state")
    p_run.add_argument("--digests", default="digests")
    p_run.add_argument("--preview", default="preview")
    p_run.set_defaults(func=_cmd_run)

    p_check = sub.add_parser("check-sources", help="check that every source is reachable")
    p_check.add_argument("--days", type=int, default=30)
    p_check.set_defaults(func=_cmd_check_sources)

    p_cron = sub.add_parser("cron", help="print GitHub cron lines for delivery.yaml")
    p_cron.set_defaults(func=_cmd_cron)

    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
