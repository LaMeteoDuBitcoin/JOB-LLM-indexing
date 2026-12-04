"""Shared helpers: repository paths, database connection and benchmark query loading."""

from __future__ import annotations

import os
import re
from pathlib import Path

import psycopg
from psycopg.rows import TupleRow

REPO_ROOT = Path(__file__).resolve().parent.parent
CONTEXT_DIR = REPO_ROOT / "context"
OUTPUT_DIR = REPO_ROOT / "output"

_QUERY_NAME = re.compile(r"^(\d+)([a-z])$")


def connect(*, read_only: bool = True, autocommit: bool = False) -> psycopg.Connection[TupleRow]:
    """Connect with the standard PG* variables, defaulting to the local Compose database."""
    conn = psycopg.connect(
        host=os.environ.get("PGHOST", "localhost"),
        port=int(os.environ.get("PGPORT", "5432")),
        user=os.environ.get("PGUSER", "job"),
        password=os.environ.get("PGPASSWORD", "job"),
        dbname=os.environ.get("PGDATABASE", "imdbload"),
        autocommit=autocommit,
    )
    conn.read_only = read_only
    return conn


def load_queries(names: list[str] | None = None) -> dict[str, str]:
    """Return the JOB queries (1a ... 33c) in natural order, optionally filtered by name."""
    found: dict[str, tuple[tuple[int, str], str]] = {}
    for path in REPO_ROOT.glob("*.sql"):
        match = _QUERY_NAME.match(path.stem)
        if match:
            key = (int(match.group(1)), match.group(2))
            found[path.stem] = (key, path.read_text().strip())
    if names is not None:
        unknown = sorted(set(names) - found.keys())
        if unknown:
            raise SystemExit(f"unknown queries: {', '.join(unknown)}")
        found = {n: found[n] for n in names}
    return {name: sql for name, (_, sql) in sorted(found.items(), key=lambda item: item[1][0])}
