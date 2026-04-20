"""Orchestration engine for scalable integrity verification."""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any

from .chunking import plan_chunks
from .db import ConnectionPair
from .fingerprint import compare_fingerprints, fingerprint_chunk, included_columns
from .manifest import ManifestStore
from .models import CheckResult, Fingerprint, Status, TableRef
from .sample import compare_sample
from .schema_check import compare_schema

logger = logging.getLogger(__name__)


class Engine:
    def __init__(self, config: dict[str, Any], run_id: str | None = None):
        self.config = config
        self.execution = config["execution"]
        self.conn = ConnectionPair(config["greenplum"], config["postgres"], self.execution)
        manifest_cfg = config["manifest"]
        self.manifest = ManifestStore(self.conn.pg, manifest_cfg["schema"], manifest_cfg["table"])
        self.run_id = run_id or datetime.now().strftime("%Y%m%d_%H%M%S")

    def run(self) -> list[CheckResult]:
        self.manifest.ensure()
        results: list[CheckResult] = []
        for table_cfg in self.config["tables"]:
            results.extend(self._run_table(table_cfg))
        return results

    def _run_table(self, table_cfg: dict[str, Any]) -> list[CheckResult]:
        table = TableRef(table_cfg.get("schema", "public"), table_cfg["name"])
        checks = set(table_cfg.get("checks", []))
        exclusions = self._exclusions(table.name)
        results: list[CheckResult] = []

        logger.info("Checking %s", table.fqn)
        if "schema" in checks:
            schema_result = compare_schema(self.conn, table_cfg, exclusions)
            results.append(schema_result)
            if schema_result.status == Status.FAIL and table_cfg.get("stop_on_schema_mismatch", True):
                return results

        columns = included_columns(self.conn, table, exclusions)
        chunks = plan_chunks(self.conn, table_cfg)

        if "fingerprint" in checks:
            results.append(self._run_fingerprints(table_cfg, table, columns, chunks))

        if "sample" in checks:
            predicate = table_cfg.get("sample_predicate", "TRUE")
            sample_result = compare_sample(
                self.conn,
                table,
                columns,
                table_cfg.get("primary_key", []),
                predicate,
                int(self.execution["sample_modulus"]),
                [int(r) for r in self.execution["sample_remainders"]],
            )
            results.append(sample_result)

        return results

    def _run_fingerprints(
        self,
        table_cfg: dict[str, Any],
        table: TableRef,
        columns: list,
        chunks: list,
    ) -> CheckResult:
        key_columns = table_cfg.get("primary_key", [])
        important_columns = table_cfg.get("important_columns", [])
        completed = self.manifest.completed_chunk_ids(self.run_id, table.schema, table.name)
        pending_chunks = [chunk for chunk in chunks if chunk.chunk_id not in completed]
        observed = []
        errors = []

        max_workers = int(self.execution.get("max_workers", 2))
        start = time.time()
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_chunk = {
                executor.submit(fingerprint_chunk, self.conn, chunk, columns, key_columns, important_columns): chunk
                for chunk in pending_chunks
            }
            for future in as_completed(future_to_chunk):
                chunk = future_to_chunk[future]
                try:
                    source, target = future.result()
                    status = _chunk_status(source, target)
                    self.manifest.upsert(self.run_id, chunk, status, source, target)
                    observed.append((chunk, source, target))
                    logger.info(
                        "%s chunk %s: %s source_count=%s target_count=%s",
                        table.fqn,
                        chunk.chunk_id,
                        status.value,
                        source.row_count,
                        target.row_count,
                    )
                except Exception as exc:
                    errors.append({"chunk_id": chunk.chunk_id, "error": str(exc)})
                    self.manifest.upsert(self.run_id, chunk, Status.ERROR, None, None, error=str(exc))

        result = compare_fingerprints(table, chunks, observed)
        result.details["run_id"] = self.run_id
        result.details["elapsed_seconds"] = round(time.time() - start, 3)
        result.details["skipped_previously_passed_chunks"] = len(completed)
        if errors:
            result.status = Status.ERROR
            result.summary = f"{len(errors)} chunk error(s); {result.summary}"
            result.mismatches.extend(errors)
        return result

    def _exclusions(self, table_name: str) -> list[str]:
        exclusions = self.config.get("column_exclusions", {})
        return sorted(set(exclusions.get("global", []) + exclusions.get("per_table", {}).get(table_name, [])))


def _chunk_status(source: Fingerprint, target: Fingerprint) -> Status:
    if source.row_count != target.row_count:
        return Status.FAIL
    if source.digest != target.digest:
        return Status.FAIL
    if {k: str(v) for k, v in source.metrics.items()} != {k: str(v) for k, v in target.metrics.items()}:
        return Status.FAIL
    return Status.PASS
