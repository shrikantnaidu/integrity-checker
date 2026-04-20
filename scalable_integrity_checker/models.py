"""Core data models for scalable integrity verification."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class Status(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    ERROR = "ERROR"
    SKIP = "SKIP"


@dataclass(frozen=True)
class ColumnMeta:
    name: str
    data_type: str
    ordinal_position: int
    is_nullable: bool
    numeric_precision: int | None = None
    numeric_scale: int | None = None
    character_maximum_length: int | None = None

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "ColumnMeta":
        return cls(
            name=row["column_name"],
            data_type=str(row["data_type"]).lower(),
            ordinal_position=int(row["ordinal_position"]),
            is_nullable=row["is_nullable"] == "YES",
            numeric_precision=row.get("numeric_precision"),
            numeric_scale=row.get("numeric_scale"),
            character_maximum_length=row.get("character_maximum_length"),
        )


@dataclass(frozen=True)
class TableRef:
    schema: str
    name: str

    @property
    def fqn(self) -> str:
        return f"{self.schema}.{self.name}"


@dataclass(frozen=True)
class Chunk:
    table: TableRef
    chunk_id: str
    predicate_sql: str
    params: tuple[Any, ...] = ()
    label: str = ""


@dataclass
class Fingerprint:
    row_count: int
    digest: str | None
    metrics: dict[str, Any] = field(default_factory=dict)


@dataclass
class CheckResult:
    table: TableRef
    check_name: str
    status: Status
    summary: str
    started_at: datetime = field(default_factory=datetime.now)
    finished_at: datetime | None = None
    details: dict[str, Any] = field(default_factory=dict)
    mismatches: list[dict[str, Any]] = field(default_factory=list)

    def finish(self) -> "CheckResult":
        self.finished_at = datetime.now()
        return self

    @property
    def duration_seconds(self) -> float:
        end = self.finished_at or datetime.now()
        return round((end - self.started_at).total_seconds(), 3)

    def to_dict(self) -> dict[str, Any]:
        return {
            "table": self.table.fqn,
            "check": self.check_name,
            "status": self.status.value,
            "summary": self.summary,
            "duration_seconds": self.duration_seconds,
            "details": self.details,
            "mismatches": self.mismatches[:100],
            "mismatch_count": len(self.mismatches),
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
        }
