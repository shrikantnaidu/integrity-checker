"""CLI entry point."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .config import load_config
from .engine import Engine
from .reporter import write_report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Scalable GP to PostgreSQL integrity checker")
    default_config = Path(__file__).resolve().parent.parent / "configs" / "scalable_config.yaml"
    parser.add_argument("--config", default=default_config, help="Path to scalable checker YAML config")
    parser.add_argument("--run-id", default=None, help="Optional run id for resumable manifests")
    parser.add_argument("--log-level", default="INFO", help="Python logging level")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s - %(message)s",
    )
    config = load_config(args.config)
    engine = Engine(config, run_id=args.run_id)
    results = engine.run()
    report_path = write_report(results, config["output"]["report_dir"], engine.run_id)
    print(f"Report written to {report_path}")
    return 1 if any(r.status.value in {"FAIL", "ERROR"} for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
