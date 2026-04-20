"""Report writing for scalable integrity runs."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from .models import CheckResult


def write_report(results: list[CheckResult], report_dir: str, run_id: str) -> Path:
    path = Path(report_dir)
    path.mkdir(parents=True, exist_ok=True)
    report_path = path / f"scalable_integrity_{run_id}.json"
    payload = {
        "generated_at": datetime.now().isoformat(),
        "run_id": run_id,
        "summary": {
            "total": len(results),
            "passed": sum(1 for r in results if r.status.value == "PASS"),
            "failed": sum(1 for r in results if r.status.value == "FAIL"),
            "errors": sum(1 for r in results if r.status.value == "ERROR"),
            "skipped": sum(1 for r in results if r.status.value == "SKIP"),
        },
        "results": [r.to_dict() for r in results],
    }
    report_path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return report_path
