"""Schema compatibility checks."""

from __future__ import annotations

from .db import ConnectionPair
from .models import CheckResult, ColumnMeta, Status, TableRef


def compare_schema(conn: ConnectionPair, table_cfg: dict, exclusions: list[str]) -> CheckResult:
    table = TableRef(table_cfg.get("schema", "public"), table_cfg["name"])
    result = CheckResult(table=table, check_name="schema", status=Status.PASS, summary="")

    gp_cols = [ColumnMeta.from_row(r) for r in conn.columns("gp", table.schema, table.name)]
    pg_cols = [ColumnMeta.from_row(r) for r in conn.columns("pg", table.schema, table.name)]
    gp_cols = [c for c in gp_cols if c.name not in exclusions]
    pg_cols = [c for c in pg_cols if c.name not in exclusions]

    mismatches = []
    gp_by_name = {c.name: c for c in gp_cols}
    pg_by_name = {c.name: c for c in pg_cols}

    for name in sorted(set(gp_by_name) - set(pg_by_name)):
        mismatches.append({"column": name, "issue": "missing_in_postgres"})
    for name in sorted(set(pg_by_name) - set(gp_by_name)):
        mismatches.append({"column": name, "issue": "extra_in_postgres"})

    for name in sorted(set(gp_by_name) & set(pg_by_name)):
        gp = gp_by_name[name]
        pg = pg_by_name[name]
        if _normalized_type(gp.data_type) != _normalized_type(pg.data_type):
            mismatches.append({
                "column": name,
                "issue": "type_mismatch",
                "greenplum": gp.data_type,
                "postgres": pg.data_type,
            })
        if gp.is_nullable != pg.is_nullable:
            mismatches.append({
                "column": name,
                "issue": "nullable_mismatch",
                "greenplum": gp.is_nullable,
                "postgres": pg.is_nullable,
            })

    result.mismatches = mismatches
    result.details["greenplum_columns"] = len(gp_cols)
    result.details["postgres_columns"] = len(pg_cols)
    if mismatches:
        result.status = Status.FAIL
        result.summary = f"{len(mismatches)} schema mismatch(es)"
    else:
        result.summary = f"Schema compatible across {len(pg_cols)} included columns"
    return result.finish()


def _normalized_type(data_type: str) -> str:
    aliases = {
        "int4": "integer",
        "int8": "bigint",
        "bool": "boolean",
        "character varying": "varchar",
    }
    return aliases.get(data_type.lower(), data_type.lower())
