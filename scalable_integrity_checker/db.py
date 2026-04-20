"""Database access layer."""

from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg import sql


def _dsn(config: dict[str, Any]) -> str:
    parts = [
        f"host={config['host']}",
        f"port={config['port']}",
        f"dbname={config['database']}",
        f"user={config['user']}",
    ]
    if config.get("password"):
        parts.append(f"password={config['password']}")
    if config.get("options"):
        parts.append(f"options={config['options']}")
    return " ".join(parts)


class Database:
    def __init__(
        self,
        config: dict[str, Any],
        statement_timeout_ms: int = 0,
        lock_timeout_ms: int = 0,
        retry_count: int = 1,
    ):
        self.dsn = _dsn(config)
        self.statement_timeout_ms = statement_timeout_ms
        self.lock_timeout_ms = lock_timeout_ms
        self.retry_count = max(1, retry_count)

    @contextmanager
    def connect(self) -> Iterator[psycopg.Connection]:
        with psycopg.connect(self.dsn, autocommit=True, row_factory=dict_row) as conn:
            if self.statement_timeout_ms:
                conn.execute("SET statement_timeout = %s", (self.statement_timeout_ms,))
            if self.lock_timeout_ms:
                conn.execute("SET lock_timeout = %s", (self.lock_timeout_ms,))
            yield conn

    def fetch_all(self, query: sql.Composable | str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        return self._with_retry(lambda: self._fetch_all_once(query, params))

    def fetch_one(self, query: sql.Composable | str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        return self._with_retry(lambda: self._fetch_one_once(query, params))

    def execute(self, query: sql.Composable | str, params: tuple[Any, ...] = ()) -> None:
        self._with_retry(lambda: self._execute_once(query, params))

    def _fetch_all_once(self, query: sql.Composable | str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return conn.execute(query, params).fetchall()

    def _fetch_one_once(self, query: sql.Composable | str, params: tuple[Any, ...]) -> dict[str, Any] | None:
        with self.connect() as conn:
            return conn.execute(query, params).fetchone()

    def _execute_once(self, query: sql.Composable | str, params: tuple[Any, ...]) -> None:
        with self.connect() as conn:
            conn.execute(query, params)

    def _with_retry(self, func):
        last_error = None
        for attempt in range(1, self.retry_count + 1):
            try:
                return func()
            except psycopg.OperationalError as exc:
                last_error = exc
                if attempt == self.retry_count:
                    break
                time.sleep(min(30, attempt * 2))
        raise last_error


class ConnectionPair:
    def __init__(self, gp_config: dict[str, Any], pg_config: dict[str, Any], execution: dict[str, Any]):
        statement_timeout_ms = int(execution.get("statement_timeout_ms", 0))
        lock_timeout_ms = int(execution.get("lock_timeout_ms", 0))
        retry_count = int(execution.get("retry_count", 1))
        self.gp = Database(gp_config, statement_timeout_ms, lock_timeout_ms, retry_count)
        self.pg = Database(pg_config, statement_timeout_ms, lock_timeout_ms, retry_count)

    def columns(self, side: str, schema: str, table: str) -> list[dict[str, Any]]:
        query = """
            SELECT column_name, data_type, ordinal_position, is_nullable,
                   character_maximum_length, numeric_precision, numeric_scale
            FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
            ORDER BY ordinal_position
        """
        db = self.gp if side == "gp" else self.pg
        return db.fetch_all(query, (schema, table))
