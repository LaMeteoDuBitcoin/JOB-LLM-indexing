"""Apply an index configuration and time the JOB queries.

Steps:

1. drop every secondary index of the ``public`` schema (primary keys are never touched; no data
   is lost, an index can always be rebuilt);
2. run the ``CREATE INDEX`` statements of the configuration (``pk`` = no secondary index), then
   ``ANALYZE``;
3. for each query, one warm-up execution then ``--runs`` timed executions, each bounded by
   ``statement_timeout``; a query that times out is not executed again;
4. write ``output/bench/<label>.csv`` (one row per execution) and ``<label>.json`` (summary).

``--keep-indexes`` skips steps 1-2 and measures the database as it is.
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from psycopg import errors, sql
from psycopg.rows import TupleRow

from db import OUTPUT_DIR, connect, load_queries

BENCH_DIR = OUTPUT_DIR / "bench"

SECONDARY_INDEXES_SQL = """
SELECT i.relname
FROM pg_index AS ix
JOIN pg_class AS i ON i.oid = ix.indexrelid
JOIN pg_namespace AS n ON n.oid = i.relnamespace
WHERE n.nspname = 'public' AND NOT ix.indisprimary
ORDER BY i.relname
"""

INDEX_SIZES_SQL = """
SELECT i.relname, t.relname, pg_get_indexdef(ix.indexrelid), pg_relation_size(ix.indexrelid)
FROM pg_index AS ix
JOIN pg_class AS i ON i.oid = ix.indexrelid
JOIN pg_class AS t ON t.oid = ix.indrelid
JOIN pg_namespace AS n ON n.oid = i.relnamespace
WHERE n.nspname = 'public' AND NOT ix.indisprimary
ORDER BY t.relname, i.relname
"""

SETTINGS = (
    "server_version",
    "shared_buffers",
    "work_mem",
    "effective_cache_size",
    "random_page_cost",
    "max_parallel_workers_per_gather",
    "jit",
)


@dataclass
class Execution:
    query: str
    run: int
    """0 is the warm-up execution, excluded from the summary."""
    seconds: float
    status: str
    """ok or timeout."""


def split_statements(text: str) -> list[str]:
    """Split a configuration file of simple statements (no ';' inside literals)."""
    lines = [line.split("--", 1)[0] for line in text.splitlines()]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


def apply_config(
    conn: psycopg.Connection[TupleRow], statements: list[str], maintenance_work_mem: str
) -> tuple[float, list[dict[str, str]]]:
    """Replace all secondary indexes by the given statements.

    A statement that fails (e.g. an index whose values exceed the B-tree row size limit) is
    reported and skipped, so the configuration is measured with the indexes that could be built.
    Returns the build time and the failed statements.
    """
    with conn.cursor() as cur:
        dropped = [row[0] for row in cur.execute(SECONDARY_INDEXES_SQL).fetchall()]
        for name in dropped:
            cur.execute(sql.SQL("DROP INDEX {}").format(sql.Identifier(name)))
        print(f"dropped {len(dropped)} secondary indexes", file=sys.stderr)

        cur.execute(
            sql.SQL("SET maintenance_work_mem = {}").format(sql.Literal(maintenance_work_mem))
        )
        failed: list[dict[str, str]] = []
        start = time.monotonic()
        for i, statement in enumerate(statements, start=1):
            t0 = time.monotonic()
            short = " ".join(statement.split())
            try:
                cur.execute(statement.encode())
                outcome = ""
            except psycopg.Error as exc:
                failed.append({"statement": short, "error": str(exc).strip()})
                outcome = f"  FAILED: {str(exc).strip().splitlines()[0]}"
            elapsed = time.monotonic() - t0
            progress = f"[{i}/{len(statements)}] {elapsed:6.1f}s"
            print(f"  {progress} {short[:90]}{outcome}", file=sys.stderr)
        build_seconds = time.monotonic() - start
        cur.execute("ANALYZE")
    return build_seconds, failed


def run_queries(
    conn: psycopg.Connection[TupleRow], queries: dict[str, str], runs: int, timeout_s: int
) -> list[Execution]:
    executions: list[Execution] = []
    with conn.cursor() as cur:
        cur.execute(sql.SQL("SET statement_timeout = {}").format(sql.Literal(f"{timeout_s}s")))
        for n, (name, text) in enumerate(queries.items(), start=1):
            for run in range(runs + 1):
                t0 = time.perf_counter()
                try:
                    cur.execute(text.encode())
                    cur.fetchall()
                    status = "ok"
                except errors.QueryCanceled:
                    status = "timeout"
                seconds = time.perf_counter() - t0
                executions.append(Execution(name, run, seconds, status))
                if status == "timeout":
                    break
            measured = [e.seconds for e in executions if e.query == name and e.run > 0]
            shown = f"{statistics.median(measured):8.3f}s" if measured else "  timeout"
            print(f"[{n:3}/{len(queries)}] {name:4} {shown}", file=sys.stderr)
    return executions


@dataclass
class Summary:
    total_seconds: float
    timeouts: list[str]
    median_seconds: dict[str, float]


def summarize(executions: list[Execution], timeout_s: int) -> Summary:
    """Median per query; a timed-out query counts as the timeout value."""
    per_query: dict[str, float] = {}
    timeouts: list[str] = []
    for name in dict.fromkeys(e.query for e in executions):
        mine = [e for e in executions if e.query == name]
        if any(e.status == "timeout" for e in mine):
            timeouts.append(name)
            per_query[name] = float(timeout_s)
        else:
            per_query[name] = statistics.median(e.seconds for e in mine if e.run > 0)
    return Summary(
        total_seconds=round(sum(per_query.values()), 3),
        timeouts=timeouts,
        median_seconds={k: round(v, 4) for k, v in per_query.items()},
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument(
        "config", help="SQL file of CREATE INDEX statements, or 'pk' for primary keys only"
    )
    parser.add_argument("--label", help="output file stem (default: config file stem)")
    parser.add_argument("--queries", help="comma-separated subset of queries (default: all)")
    parser.add_argument("--runs", type=int, default=3, help="timed runs after the warm-up")
    parser.add_argument("--timeout", type=int, default=300, help="per-execution timeout (s)")
    parser.add_argument("--maintenance-work-mem", default="1GB")
    parser.add_argument(
        "--keep-indexes", action="store_true", help="measure the current indexes as they are"
    )
    args = parser.parse_args()

    statements: list[str] = []
    if args.config != "pk":
        statements = split_statements(Path(args.config).read_text())
    label = args.label or ("pk" if args.config == "pk" else Path(args.config).stem)
    queries = load_queries(args.queries.split(",") if args.queries else None)
    started = datetime.now(UTC)

    with connect(read_only=False, autocommit=True) as conn:
        build_seconds = None
        failed: list[dict[str, str]] = []
        if not args.keep_indexes:
            build_seconds, failed = apply_config(conn, statements, args.maintenance_work_mem)
        with conn.cursor() as cur:
            indexes = [
                {"name": r[0], "table": r[1], "definition": r[2], "bytes": r[3]}
                for r in cur.execute(INDEX_SIZES_SQL).fetchall()
            ]
            settings = {
                s: cur.execute(sql.SQL("SHOW {}").format(sql.Identifier(s))).fetchone()
                for s in SETTINGS
            }
        executions = run_queries(conn, queries, args.runs, args.timeout)

    BENCH_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = BENCH_DIR / f"{label}.csv"
    with csv_path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["query", "run", "seconds", "status"])
        writer.writeheader()
        writer.writerows(asdict(e) for e in executions)

    summary = summarize(executions, args.timeout)
    record = {
        "label": label,
        "config": args.config,
        "started_at": started.isoformat(),
        "runs": args.runs,
        "timeout_seconds": args.timeout,
        "index_build_seconds": None if build_seconds is None else round(build_seconds, 1),
        "failed_statements": failed,
        "secondary_indexes": indexes,
        "secondary_index_bytes": sum(int(i["bytes"] or 0) for i in indexes),
        "settings": {k: v[0] if v else None for k, v in settings.items()},
        **asdict(summary),
    }
    json_path = BENCH_DIR / f"{label}.json"
    json_path.write_text(json.dumps(record, indent=2) + "\n")
    print(
        f"total {summary.total_seconds}s over {len(queries)} queries, "
        f"{len(summary.timeouts)} timeouts (counted as {args.timeout}s), "
        f"{len(failed)} index statements failed; wrote {csv_path} and {json_path}"
    )


if __name__ == "__main__":
    main()
