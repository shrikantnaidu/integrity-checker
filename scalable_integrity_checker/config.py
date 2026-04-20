"""Configuration loader for the scalable integrity checker."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml


DEFAULT_EXECUTION = {
    "max_workers": 2,
    "statement_timeout_ms": 0,
    "lock_timeout_ms": 0,
    "retry_count": 1,
    "sample_modulus": 10000,
    "sample_remainders": [0],
}


def _expand_env(value: Any) -> Any:
    if isinstance(value, str):
        pattern = re.compile(r"\$\{(\w+)\}")
        return pattern.sub(lambda m: os.environ.get(m.group(1), m.group(0)), value)
    if isinstance(value, list):
        return [_expand_env(v) for v in value]
    if isinstance(value, dict):
        return {k: _expand_env(v) for k, v in value.items()}
    return value


def load_config(path: str | Path) -> dict[str, Any]:
    config_path = Path(path)
    with config_path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}

    config = _expand_env(raw)
    _apply_defaults(config)
    _validate(config)
    return config


def _apply_defaults(config: dict[str, Any]) -> None:
    config.setdefault("execution", {})
    for key, value in DEFAULT_EXECUTION.items():
        config["execution"].setdefault(key, value)

    config.setdefault("manifest", {})
    config["manifest"].setdefault("schema", "integrity_audit")
    config["manifest"].setdefault("table", "chunk_manifest")

    config.setdefault("output", {})
    config["output"].setdefault("report_dir", "./scalable_reports")
    config["output"].setdefault("format", "json")

    config.setdefault("column_exclusions", {"global": [], "per_table": {}})


def _validate(config: dict[str, Any]) -> None:
    for section in ["greenplum", "postgres", "tables"]:
        if section not in config:
            raise ValueError(f"Missing required config section: {section}")

    for db_section in ["greenplum", "postgres"]:
        for key in ["host", "port", "database", "user"]:
            if key not in config[db_section]:
                raise ValueError(f"Missing {db_section}.{key}")

    for table in config["tables"]:
        if "name" not in table:
            raise ValueError("Every table entry must include name")
        table.setdefault("schema", "public")
        table.setdefault("primary_key", [])
        table.setdefault("mode", "standard")
        table.setdefault("checks", ["schema", "fingerprint", "sample"])
        table.setdefault("important_columns", [])
        table.setdefault("chunking", {"strategy": "whole_table"})
