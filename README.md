# Scalable GP to PostgreSQL Integrity Checker

This is an alternate implementation for very large Greenplum to PostgreSQL migrations where full row-by-row comparison from Python is not practical.

The design is built around four ideas:

- Compare schema first, including excluded columns.
- Plan deterministic chunks from configured partition/date/id ranges.
- Compute compact database-side fingerprints for each chunk on both systems.
- Persist chunk results into a target-side manifest table so runs are resumable and auditable.

## Problem This Solves

After a Greenplum to PostgreSQL migration, the hardest question is usually not whether the table exists or whether the row count looks right. The hard question is:

> Did all important data arrive in PostgreSQL exactly as expected?

For multi-terabyte tables, pulling every row into Python and comparing values directly is usually not realistic. It creates huge network movement, long runtimes, memory pressure, and painful restart behavior.

This checker avoids that pattern. It pushes the expensive scan work into Greenplum and PostgreSQL, where the data already lives, and brings only compact evidence back to Python.

## Strategy

The checker uses a layered strategy. Each layer answers a different integrity question.

### 1. Schema Compatibility

Before comparing data, the checker reads `information_schema.columns` from both Greenplum and PostgreSQL.

It checks:

- missing columns
- extra columns
- type mismatches
- nullable mismatches
- globally excluded columns
- per-table excluded columns

If schemas differ, data comparison can be misleading. By default, a schema mismatch stops checks for that table.

### 2. Deterministic Chunking

Large tables are split into predictable chunks using config-driven predicates.

Supported chunking modes:

- `date_range`: good for partitioned facts, events, sales, ledgers, and history tables.
- `numeric_range`: good for monotonically increasing ids.
- `explicit_predicates`: good for business partitions such as fiscal year, region, active/inactive status, or migration batch.
- `whole_table`: only for small tables.

The important part is that the same chunk predicate runs on both systems. For example:

```sql
sale_date >= DATE '2025-01-01' AND sale_date < DATE '2025-02-01'
```

That chunk is fingerprinted independently on Greenplum and PostgreSQL. If it passes, the result is stored in the manifest and can be skipped on resume.

### 3. Canonical Row Serialization

For each row in a chunk, the checker builds a stable text representation of included columns.

It normalizes common differences:

- `NULL` becomes an explicit marker.
- timestamps are formatted consistently.
- dates are formatted consistently.
- numerics are converted to stable text.
- padded text is right-trimmed to reduce Greenplum/Postgres `char` formatting noise.

Each row becomes a row hash inside the database. Python does not fetch all rows.

### 4. Chunk Fingerprint

For every chunk, each database returns compact evidence:

- row count
- chunk digest
- important-column null counts
- important-column numeric sums
- important-column min/max values

The checker compares Greenplum evidence with PostgreSQL evidence.

If all evidence matches, the chunk passes. If row counts, digests, or metrics differ, the chunk fails and the manifest records the exact predicate to investigate.

This is the main integrity check.

### 5. Important Column Metrics

The `important_columns` list is for business-critical fields. Examples:

- amount
- quantity
- status
- business date
- customer id
- account id
- fiscal year

For these columns, the checker adds targeted metrics such as null count, sum, min, and max. This gives readable evidence beyond a digest mismatch.

Avoid adding every column blindly. On very wide tables, use this for columns that matter to business validation.

### 6. Deterministic Sampling

Sampling is used as extra confidence and human-readable drilldown support.

The checker does not use:

```sql
ORDER BY random()
```

That pattern is expensive on very large tables.

Instead, it uses deterministic hash sampling based on the primary key:

```sql
mod(abs(hashtext(primary_key_text)), sample_modulus) IN (...)
```

This means:

- the same logical sample is selected on both systems
- the sample can be repeated later
- no full random sort is needed
- source-only and target-only sample mismatches can be detected

Sampling is useful, but it is not the proof layer. The chunk fingerprint is the stronger check.

### 7. Manifest-Driven Resume

Every chunk result is written to a manifest table in the target PostgreSQL database:

```sql
integrity_audit.chunk_manifest
```

The manifest stores:

- run id
- schema and table
- chunk id
- chunk predicate
- status
- source count
- target count
- source digest
- target digest
- source metrics
- target metrics
- error, if any
- check timestamp

When you re-run with the same `--run-id`, chunks that already passed are skipped. This is useful for long-running checks across large tables.

## What This Proves

For critical tables, `fingerprint` reads every included row and column inside each database and compares compact chunk evidence in Python. This avoids pulling 3 TB through the client while still giving deterministic coverage for configured columns.

Sampling is treated as extra confidence and drilldown support. It is deterministic hash sampling, not `ORDER BY random()`.

No hash-based approach can mathematically eliminate hash-collision probability, but this approach gives practical full-data assurance without client-side full-row transfer. For critical financial or regulatory tables, combine fingerprints with business rules, important-column metrics, deterministic sampling, and failed-chunk drilldown.

## Run

Install dependencies:

```powershell
pip install -r requirements.txt
```

From inside this directory:

```powershell
python -m scalable_integrity_checker
```

Or install as an editable local package:

```powershell
pip install -e .
scalable-integrity-checker
```

To resume or re-check under a known audit id:

```powershell
python -m scalable_integrity_checker --run-id migration_20260417
```

Passed chunks for the same run id are skipped on later runs.

## Config Concepts

`chunking.strategy` supports:

- `whole_table`: one chunk; suitable only for small tables.
- `date_range`: explicit date windows such as months or days.
- `numeric_range`: fixed numeric id windows.
- `explicit_predicates`: hand-authored predicates for business partitions.

Use `important_columns` for cheap column-level facts like null counts, numeric sums, and min/max values. Avoid exact distinct counts on multi-terabyte tables unless you have a very specific reason.

Minimal table example:

```yaml
tables:
  - schema: "public"
    name: "sales"
    primary_key: ["sale_id"]
    checks: ["schema", "fingerprint", "sample"]
    important_columns:
      - "sale_amount"
      - "sale_date"
      - "customer_id"
    chunking:
      strategy: "date_range"
      column: "sale_date"
      ranges:
        - id: "2025_01"
          start: "2025-01-01"
          end: "2025-02-01"
```

Choose chunks that match how the table is naturally accessed or partitioned. Monthly or daily chunks are usually better than arbitrary id ranges for time-series fact tables.

## Manifest

The checker creates this table in the target Postgres database:

```sql
integrity_audit.chunk_manifest
```

It stores source count, target count, source digest, target digest, metrics, status, predicate, and run id for each chunk.

Example manifest query:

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

Failed chunks can be inspected with:

```sql
SELECT
    table_schema,
    table_name,
    chunk_id,
    predicate_sql,
    source_count,
    target_count,
    source_digest,
    target_digest,
    error
FROM integrity_audit.chunk_manifest
WHERE status <> 'PASS'
ORDER BY checked_at DESC;
```

## How To Interpret Results

- `PASS`: schema, fingerprint, or sample check matched.
- `FAIL`: the check completed and found a mismatch.
- `ERROR`: the check could not complete, usually due to SQL, connectivity, timeout, or database execution errors.
- `SKIP`: the check was intentionally skipped, often because required config such as primary key is missing.

For a failed fingerprint chunk, start with the manifest `predicate_sql`. That predicate defines the exact source and target slice that disagreed.

Recommended triage order:

1. Check source and target row counts for the chunk.
2. Check important-column metric differences.
3. Run a narrower deterministic sample or manual SQL inside the failed predicate.
4. Split the failed chunk into smaller predicates and re-run.

## When To Use This

Use this checker when:

- data has already been migrated from Greenplum to PostgreSQL
- Greenplum source is still available for comparison
- tables are too large for client-side row comparison
- row counts and table sizes already look correct, but value integrity still needs evidence
- critical tables need resumable, auditable validation

Keep the source stable while checks run. If the source is still changing, use a consistent cutoff predicate such as a batch id, migration timestamp, or frozen business date range.

## Directory Layout

```text
scalable_integrity_checker/
  scalable_integrity_checker/
    __main__.py
    engine.py
    sql.py
    ...
  configs/scalable_config.yaml
  docs/SNIPPETS.md
  reports/
  requirements.txt
  pyproject.toml
  README.md
```

The root-level `config.yaml` and `requirements.txt` in the parent workspace belong to the original seed implementation. This standalone scalable directory has its own `configs/scalable_config.yaml` and `requirements.txt`, so it can be uploaded to GitHub independently.

## Caveats

The digest uses a compact aggregate over row MD5 segments. It is far cheaper than row transfer and avoids giant ordered string aggregation, but any hash-based proof is still probabilistic at the hash-collision level. For practical migration assurance, combine it with schema checks, important-column metrics, deterministic sampling, and failed-chunk drilldown.
