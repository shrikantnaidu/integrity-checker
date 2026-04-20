"""Chunk fingerprint checks."""

from __future__ import annotations

from typing import Any

from .db import ConnectionPair
from .models import CheckResult, Chunk, ColumnMeta, Fingerprint, Status, TableRef
from .sql import chunk_fingerprint_sql


def included_columns(conn: ConnectionPair, table: TableRef, exclusions: list[str]) -> list[ColumnMeta]:
    pg_rows = conn.columns("pg", table.schema, table.name)
    return [ColumnMeta.from_row(row) for row in pg_rows if row["column_name"] not in exclusions]


def fingerprint_chunk(
    conn: ConnectionPair,
    chunk: Chunk,
    columns: list[ColumnMeta],
    key_columns: list[str],
    important_columns: list[str],
) -> tuple[Fingerprint, Fingerprint]:
    query = chunk_fingerprint_sql(chunk.table, columns, key_columns, chunk.predicate_sql, important_columns)
    gp_row = conn.gp.fetch_one(query, chunk.params) or {}
    pg_row = conn.pg.fetch_one(query, chunk.params) or {}
    return _to_fingerprint(gp_row), _to_fingerprint(pg_row)


def compare_fingerprints(
    table: TableRef,
    chunks: list[Chunk],
    observed: list[tuple[Chunk, Fingerprint, Fingerprint]],
) -> CheckResult:
    mismatches: list[dict[str, Any]] = []
    for chunk, source, target in observed:
        if source.row_count != target.row_count:
            mismatches.append({
                "chunk_id": chunk.chunk_id,
                "issue": "row_count_mismatch",
                "source": source.row_count,
                "target": target.row_count,
                "predicate": chunk.predicate_sql,
            })
        if source.digest != target.digest:
            mismatches.append({
                "chunk_id": chunk.chunk_id,
                "issue": "digest_mismatch",
                "source_digest": source.digest,
                "target_digest": target.digest,
                "predicate": chunk.predicate_sql,
            })
        for key in sorted(set(source.metrics) | set(target.metrics)):
            if str(source.metrics.get(key)) != str(target.metrics.get(key)):
                mismatches.append({
                    "chunk_id": chunk.chunk_id,
                    "issue": "metric_mismatch",
                    "metric": key,
                    "source": source.metrics.get(key),
                    "target": target.metrics.get(key),
                    "predicate": chunk.predicate_sql,
                })

    status = Status.FAIL if mismatches else Status.PASS
    summary = (
        f"{len(mismatches)} mismatch(es) across {len(chunks)} chunk(s)"
        if mismatches
        else f"All {len(chunks)} chunk fingerprint(s) matched"
    )
    result = CheckResult(table=table, check_name="fingerprint", status=status, summary=summary)
    result.details["chunks_checked"] = len(observed)
    result.mismatches = mismatches
    return result.finish()


def _to_fingerprint(row: dict[str, Any]) -> Fingerprint:
    metrics = {
        key: value
        for key, value in row.items()
        if key not in {"row_count", "digest"}
    }
    return Fingerprint(row_count=int(row.get("row_count") or 0), digest=row.get("digest"), metrics=metrics)
