"""Deterministic chunk planning."""

from __future__ import annotations

from .db import ConnectionPair
from .models import Chunk, TableRef


def plan_chunks(conn: ConnectionPair, table_cfg: dict) -> list[Chunk]:
    table = TableRef(table_cfg.get("schema", "public"), table_cfg["name"])
    chunking = table_cfg.get("chunking", {"strategy": "whole_table"})
    strategy = chunking.get("strategy", "whole_table")

    if strategy == "whole_table":
        return [Chunk(table=table, chunk_id="whole", predicate_sql="TRUE", label="whole table")]

    if strategy == "explicit_predicates":
        chunks = []
        for index, item in enumerate(chunking.get("predicates", []), start=1):
            chunk_id = str(item.get("id", index))
            predicate = item["where"]
            chunks.append(Chunk(table=table, chunk_id=chunk_id, predicate_sql=predicate, label=predicate))
        return chunks

    if strategy == "date_range":
        return _date_range_chunks(table, chunking)

    if strategy == "numeric_range":
        return _numeric_range_chunks(conn, table, chunking)

    raise ValueError(f"Unsupported chunking strategy for {table.fqn}: {strategy}")


def _date_range_chunks(table: TableRef, chunking: dict) -> list[Chunk]:
    column = chunking["column"]
    ranges = chunking.get("ranges", [])
    chunks = []
    for index, item in enumerate(ranges, start=1):
        start = item["start"]
        end = item["end"]
        chunk_id = str(item.get("id", f"{start}_{end}")).replace(":", "_")
        predicate = f'"{column}" >= DATE \'{start}\' AND "{column}" < DATE \'{end}\''
        chunks.append(Chunk(table=table, chunk_id=chunk_id, predicate_sql=predicate, label=f"{start} <= {column} < {end}"))
    return chunks


def _numeric_range_chunks(conn: ConnectionPair, table: TableRef, chunking: dict) -> list[Chunk]:
    column = chunking["column"]
    chunk_size = int(chunking["chunk_size"])
    bounds = chunking.get("bounds")
    if bounds:
        minimum = int(bounds["min"])
        maximum = int(bounds["max"])
    else:
        row = conn.pg.fetch_one(
            f'SELECT min("{column}") AS min_value, max("{column}") AS max_value FROM "{table.schema}"."{table.name}"'
        )
        if not row or row["min_value"] is None:
            return [Chunk(table=table, chunk_id="empty", predicate_sql="FALSE", label="empty target")]
        minimum = int(row["min_value"])
        maximum = int(row["max_value"])

    chunks = []
    current = minimum
    while current <= maximum:
        end = current + chunk_size
        predicate = f'"{column}" >= {current} AND "{column}" < {end}'
        chunks.append(Chunk(table=table, chunk_id=f"{current}_{end}", predicate_sql=predicate, label=predicate))
        current = end
    return chunks
