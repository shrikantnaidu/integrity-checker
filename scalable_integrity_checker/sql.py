"""SQL rendering helpers."""

from __future__ import annotations

from typing import Iterable

from psycopg import sql

from .models import ColumnMeta, TableRef


def ident(name: str) -> sql.Identifier:
    return sql.Identifier(name)


def table_ident(table: TableRef) -> sql.Composed:
    return sql.SQL(".").join([ident(table.schema), ident(table.name)])


def quote_identifier_list(names: Iterable[str]) -> sql.Composed:
    return sql.SQL(", ").join(ident(name) for name in names)


def canonical_column_expr(column: ColumnMeta) -> sql.Composed:
    name = ident(column.name)
    dtype = column.data_type
    if "timestamp" in dtype:
        value = sql.SQL("to_char({col} AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"')").format(col=name)
    elif dtype == "date":
        value = sql.SQL("to_char({col}, 'YYYY-MM-DD')").format(col=name)
    elif any(t in dtype for t in ["numeric", "decimal", "real", "double", "integer", "bigint", "smallint"]):
        value = sql.SQL("trim(trailing '.' from trim(trailing '0' from ({col})::text))").format(col=name)
    elif "boolean" in dtype:
        value = sql.SQL("CASE WHEN {col} THEN 'true' ELSE 'false' END").format(col=name)
    else:
        value = sql.SQL("rtrim(({col})::text)").format(col=name)
    return sql.SQL("COALESCE({value}, '<NULL>')").format(value=value)


def row_digest_expr(columns: list[ColumnMeta]) -> sql.Composed:
    parts = []
    for column in columns:
        parts.append(sql.Literal(column.name))
        parts.append(canonical_column_expr(column))
    concat_expr = sql.SQL(" || chr(31) || ").join(parts)
    return sql.SQL("md5({expr})").format(expr=concat_expr)


def chunk_fingerprint_sql(
    table: TableRef,
    columns: list[ColumnMeta],
    key_columns: list[str],
    predicate_sql: str,
    important_columns: list[str],
) -> sql.Composed:
    row_digest = row_digest_expr(columns)
    metric_exprs = [
        sql.SQL("count(*)::bigint AS row_count"),
        sql.SQL(
            """
            md5(concat_ws('|',
                count(*)::text,
                COALESCE(sum(hashtext(row_hash)::bigint), 0)::text,
                COALESCE(sum(hashtext(reverse(row_hash))::bigint), 0)::text,
                COALESCE(sum(hashtext(substr(row_hash, 1, 16))::bigint), 0)::text,
                COALESCE(sum(hashtext(substr(row_hash, 17, 16))::bigint), 0)::text
            )) AS digest
            """
        ),
    ]
    by_name = {c.name: c for c in columns}
    for column_name in important_columns:
        column = by_name.get(column_name)
        if not column:
            continue
        col_ident = ident(column_name)
        metric_exprs.append(
            sql.SQL("count(*) FILTER (WHERE {col} IS NULL)::bigint AS {alias}").format(
                col=col_ident,
                alias=ident(f"{column_name}__nulls"),
            )
        )
        if any(t in column.data_type for t in ["numeric", "decimal", "integer", "bigint", "smallint"]):
            metric_exprs.extend([
                sql.SQL("sum({col})::text AS {alias}").format(col=col_ident, alias=ident(f"{column_name}__sum")),
                sql.SQL("min({col})::text AS {alias}").format(col=col_ident, alias=ident(f"{column_name}__min")),
                sql.SQL("max({col})::text AS {alias}").format(col=col_ident, alias=ident(f"{column_name}__max")),
            ])
        elif "date" in column.data_type or "timestamp" in column.data_type:
            metric_exprs.extend([
                sql.SQL("min({col})::text AS {alias}").format(col=col_ident, alias=ident(f"{column_name}__min")),
                sql.SQL("max({col})::text AS {alias}").format(col=col_ident, alias=ident(f"{column_name}__max")),
            ])

    return sql.SQL(
        """
        WITH base AS (
            SELECT {all_cols}, {row_digest} AS row_hash
            FROM {table}
            WHERE {predicate}
        )
        SELECT {metrics}
        FROM base
        """
    ).format(
        all_cols=quote_identifier_list([c.name for c in columns]),
        row_digest=row_digest,
        table=table_ident(table),
        predicate=sql.SQL(predicate_sql),
        metrics=sql.SQL(", ").join(metric_exprs),
    )


def deterministic_sample_sql(
    table: TableRef,
    columns: list[ColumnMeta],
    key_columns: list[str],
    modulus: int,
    remainders: list[int],
    predicate_sql: str,
) -> sql.Composed:
    if not key_columns:
        raise ValueError("Deterministic sampling requires primary_key columns")
    key_expr = sql.SQL(" || '|' || ").join(
        sql.SQL("COALESCE({col}::text, '<NULL>')").format(col=ident(k)) for k in key_columns
    )
    remainder_list = sql.SQL(", ").join(sql.Literal(int(r)) for r in remainders)
    return sql.SQL(
        """
        SELECT {cols}
        FROM {table}
        WHERE {predicate}
          AND mod(abs(hashtext({key_expr})), {modulus}) IN ({remainders})
        ORDER BY {order_by}
        """
    ).format(
        cols=quote_identifier_list([c.name for c in columns]),
        table=table_ident(table),
        predicate=sql.SQL(predicate_sql),
        key_expr=key_expr,
        modulus=sql.Literal(int(modulus)),
        remainders=remainder_list,
        order_by=quote_identifier_list(key_columns),
    )
