"""Deterministic sample checks."""

from __future__ import annotations

from .db import ConnectionPair
from .models import CheckResult, ColumnMeta, Status, TableRef
from .sql import deterministic_sample_sql


def compare_sample(
    conn: ConnectionPair,
    table: TableRef,
    columns: list[ColumnMeta],
    key_columns: list[str],
    predicate_sql: str,
    modulus: int,
    remainders: list[int],
) -> CheckResult:
    result = CheckResult(table=table, check_name="sample", status=Status.PASS, summary="")
    if not key_columns:
        result.status = Status.SKIP
        result.summary = "No primary key configured for deterministic sample"
        return result.finish()

    query = deterministic_sample_sql(table, columns, key_columns, modulus, remainders, predicate_sql)
    gp_rows = conn.gp.fetch_all(query)
    pg_rows = conn.pg.fetch_all(query)

    def key(row: dict) -> tuple:
        return tuple(row[k] for k in key_columns)

    gp_by_key = {key(row): row for row in gp_rows}
    pg_by_key = {key(row): row for row in pg_rows}
    mismatches = []

    for row_key in sorted(set(gp_by_key) | set(pg_by_key)):
        gp_row = gp_by_key.get(row_key)
        pg_row = pg_by_key.get(row_key)
        if gp_row is None:
            mismatches.append({"pk": row_key, "issue": "missing_in_source"})
            continue
        if pg_row is None:
            mismatches.append({"pk": row_key, "issue": "missing_in_target"})
            continue
        for column in columns:
            if str(gp_row.get(column.name)) != str(pg_row.get(column.name)):
                mismatches.append({
                    "pk": row_key,
                    "column": column.name,
                    "source": str(gp_row.get(column.name))[:200],
                    "target": str(pg_row.get(column.name))[:200],
                })

    result.mismatches = mismatches
    result.details["source_sample_rows"] = len(gp_rows)
    result.details["target_sample_rows"] = len(pg_rows)
    if mismatches:
        result.status = Status.FAIL
        result.summary = f"{len(mismatches)} deterministic sample mismatch(es)"
    else:
        result.summary = f"Sample matched for {len(pg_rows)} target row(s)"
    return result.finish()
