# Snippets

Useful snippets for setting up, running, and inspecting the scalable checker.

## Install

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Or install the package locally:

```powershell
pip install -e .
```

## Environment Variables

```powershell
$env:GP_PASSWORD = "your_greenplum_password"
$env:PG_PASSWORD = "your_postgres_password"
```

## Run With Default Config

From inside the `scalable_integrity_checker` directory:

```powershell
python -m scalable_integrity_checker
```

Or, after `pip install -e .`:

```powershell
scalable-integrity-checker
```

## Resume A Known Run

```powershell
python -m scalable_integrity_checker --run-id migration_20260420
```

Passed chunks for the same run id are skipped.

## Run With A Custom Config

```powershell
python -m scalable_integrity_checker --config .\configs\scalable_config.yaml
```

## Inspect Manifest Results

```sql
SELECT
    run_id,
    table_schema,
    table_name,
    status,
    count(*) AS chunks,
    sum(source_count) AS source_rows,
    sum(target_count) AS target_rows
FROM integrity_audit.chunk_manifest
GROUP BY run_id, table_schema, table_name, status
ORDER BY run_id, table_schema, table_name, status;
```

## Inspect Failed Chunks

```sql
SELECT
    run_id,
    table_schema,
    table_name,
    chunk_id,
    predicate_sql,
    source_count,
    target_count,
    source_digest,
    target_digest,
    error,
    checked_at
FROM integrity_audit.chunk_manifest
WHERE status <> 'PASS'
ORDER BY checked_at DESC;
```

## Date Range Chunk Config

```yaml
chunking:
  strategy: "date_range"
  column: "business_date"
  ranges:
    - id: "2026_01"
      start: "2026-01-01"
      end: "2026-02-01"
```

## Numeric Range Chunk Config

```yaml
chunking:
  strategy: "numeric_range"
  column: "order_id"
  chunk_size: 10000000
```

## Explicit Predicate Chunk Config

```yaml
chunking:
  strategy: "explicit_predicates"
  predicates:
    - id: "fy2025"
      where: "fiscal_year = 2025"
    - id: "fy2026"
      where: "fiscal_year = 2026"
```
