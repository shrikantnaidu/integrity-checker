"""
Scalable Greenplum to PostgreSQL integrity checker.

This alternate implementation focuses on very large tables: deterministic
chunks, database-side fingerprints, resumable manifests, and targeted
drilldown instead of Python-side full-row comparison.
"""

__version__ = "0.1.0"
