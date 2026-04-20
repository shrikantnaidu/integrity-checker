"""Target-side manifest persistence."""

from __future__ import annotations

import json

from psycopg import sql

from .db import Database
from .models import Chunk, Fingerprint, Status


class ManifestStore:
    def __init__(self, pg: Database, schema: str, table: str):
        self.pg = pg
        self.schema = schema
        self.table = table

    def ensure(self) -> None:
        self.pg.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(self.schema)))
        self.pg.execute(
            sql.SQL(
                """
                CREATE TABLE IF NOT EXISTS {}.{} (
                    run_id text NOT NULL,
                    table_schema text NOT NULL,
                    table_name text NOT NULL,
                    chunk_id text NOT NULL,
                    predicate_sql text NOT NULL,
                    status text NOT NULL,
                    source_count bigint,
                    target_count bigint,
                    source_digest text,
                    target_digest text,
                    source_metrics jsonb,
                    target_metrics jsonb,
                    error text,
                    checked_at timestamptz NOT NULL DEFAULT now(),
                    PRIMARY KEY (run_id, table_schema, table_name, chunk_id)
                )
                """
            ).format(sql.Identifier(self.schema), sql.Identifier(self.table))
        )

    def upsert(
        self,
        run_id: str,
        chunk: Chunk,
        status: Status,
        source: Fingerprint | None,
        target: Fingerprint | None,
        error: str | None = None,
    ) -> None:
        self.pg.execute(
            sql.SQL(
                """
                INSERT INTO {}.{} (
                    run_id, table_schema, table_name, chunk_id, predicate_sql, status,
                    source_count, target_count, source_digest, target_digest,
                    source_metrics, target_metrics, error, checked_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, now())
                ON CONFLICT (run_id, table_schema, table_name, chunk_id)
                DO UPDATE SET
                    status = EXCLUDED.status,
                    source_count = EXCLUDED.source_count,
                    target_count = EXCLUDED.target_count,
                    source_digest = EXCLUDED.source_digest,
                    target_digest = EXCLUDED.target_digest,
                    source_metrics = EXCLUDED.source_metrics,
                    target_metrics = EXCLUDED.target_metrics,
                    error = EXCLUDED.error,
                    checked_at = now()
                """
            ).format(sql.Identifier(self.schema), sql.Identifier(self.table)),
            (
                run_id,
                chunk.table.schema,
                chunk.table.name,
                chunk.chunk_id,
                chunk.predicate_sql,
                status.value,
                source.row_count if source else None,
                target.row_count if target else None,
                source.digest if source else None,
                target.digest if target else None,
                json.dumps(source.metrics if source else {}),
                json.dumps(target.metrics if target else {}),
                error,
            ),
        )

    def completed_chunk_ids(self, run_id: str, table_schema: str, table_name: str) -> set[str]:
        rows = self.pg.fetch_all(
            sql.SQL(
                """
                SELECT chunk_id
                FROM {}.{}
                WHERE run_id = %s
                  AND table_schema = %s
                  AND table_name = %s
                  AND status = 'PASS'
                """
            ).format(sql.Identifier(self.schema), sql.Identifier(self.table)),
            (run_id, table_schema, table_name),
        )
        return {str(row["chunk_id"]) for row in rows}
