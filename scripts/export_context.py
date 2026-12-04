"""Export the JOB database schema, volumes and column statistics for LLM prompts.

The script only reads catalog views (pg_class, pg_attribute, pg_stats, pg_index) and writes:

- ``context/schema_stats.json``: the complete structured export, reused by later scripts;
- ``context/schema_stats.md``: a compact text version meant to be pasted into an LLM prompt, with
  exact statistics next to the pg_stats planner estimates;
- ``context/schema_stats_pgstats.md``: the same text with the pg_stats estimates only, to measure
  how much the exact statistics help the LLM.

Connection settings come from the standard ``PG*`` environment variables and default to the
local Docker Compose database described in the README.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import TupleRow

from db import CONTEXT_DIR, connect

# The JOB schema declares no foreign keys. These join targets come from the IMDb/JOB schema and
# from the join predicates used by the benchmark queries. Columns absent from this mapping (for
# example ``imdb_id``, an external identifier) are not join keys.
JOIN_TARGETS: dict[str, str] = {
    "movie_id": "title.id",
    "linked_movie_id": "title.id",
    "episode_of_id": "title.id",
    "person_id": "name.id",
    "person_role_id": "char_name.id",
    "company_id": "company_name.id",
    "company_type_id": "company_type.id",
    "info_type_id": "info_type.id",
    "keyword_id": "keyword.id",
    "kind_id": "kind_type.id",
    "link_type_id": "link_type.id",
    "role_id": "role_type.id",
    "subject_id": "comp_cast_type.id",
    "status_id": "comp_cast_type.id",
}

MCV_LIMIT = 5
MCV_VALUE_MAX_CHARS = 40
MCV_MIN_FREQUENCY = 0.01
# Small dimension tables (info_type, kind_type, ...) are exported with their full content: the
# benchmark queries filter on their labels (e.g. it.info = 'top 250 rank'), not on ids.
LOOKUP_MAX_ROWS = 200
# Largest B-tree index entry on 8 kB pages: CREATE INDEX fails if one stored value exceeds it.
BTREE_MAX_ENTRY_BYTES = 2704

TABLES_SQL = """
SELECT c.relname, c.reltuples::bigint, pg_relation_size(c.oid), pg_total_relation_size(c.oid)
FROM pg_class AS c
JOIN pg_namespace AS n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind = 'r'
ORDER BY c.relname
"""

COLUMNS_SQL = """
SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull
FROM pg_attribute AS a
JOIN pg_class AS c ON c.oid = a.attrelid
JOIN pg_namespace AS n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped
ORDER BY c.relname, a.attnum
"""

STATS_SQL = """
SELECT tablename, attname, n_distinct, null_frac, avg_width, correlation,
       most_common_vals::text::text[], most_common_freqs
FROM pg_stats
WHERE schemaname = 'public'
"""

INDEXES_SQL = """
SELECT t.relname, i.relname, pg_get_indexdef(ix.indexrelid), ix.indisprimary,
       pg_relation_size(ix.indexrelid)
FROM pg_index AS ix
JOIN pg_class AS i ON i.oid = ix.indexrelid
JOIN pg_class AS t ON t.oid = ix.indrelid
JOIN pg_namespace AS n ON n.oid = t.relnamespace
WHERE n.nspname = 'public'
ORDER BY t.relname, i.relname
"""


@dataclass
class CommonValue:
    value: str
    frequency: float


@dataclass
class ColumnStats:
    n_distinct: float
    """Estimated number of distinct values (negative pg_stats ratios converted to counts)."""
    null_frac: float
    avg_width: int
    correlation: float | None
    most_common: list[CommonValue] = field(default_factory=list)


@dataclass
class Column:
    name: str
    data_type: str
    not_null: bool
    references: str | None
    stats: ColumnStats | None = None
    """pg_stats planner estimates (sampled, may be far off)."""
    exact_distinct: int | None = None
    """COUNT(DISTINCT col) over the whole table."""
    exact_null_frac: float | None = None
    max_bytes: int | None = None
    """Longest value in bytes (text columns only)."""
    too_long_for_btree: int | None = None
    """Number of values whose stored size exceeds BTREE_MAX_ENTRY_BYTES (text columns only)."""


@dataclass
class Index:
    name: str
    definition: str
    is_primary: bool
    size_bytes: int


@dataclass
class Table:
    name: str
    rows: int
    data_bytes: int
    total_bytes: int
    columns: list[Column] = field(default_factory=list)
    indexes: list[Index] = field(default_factory=list)
    lookup_values: dict[int, str] | None = None
    """Full content (id -> label) of small dimension tables."""


def fetch_tables(conn: psycopg.Connection[TupleRow]) -> dict[str, Table]:
    tables: dict[str, Table] = {}
    with conn.cursor() as cur:
        for name, rows, data_bytes, total_bytes in cur.execute(TABLES_SQL):
            tables[name] = Table(
                name=name,
                rows=int(rows),
                data_bytes=int(data_bytes),
                total_bytes=int(total_bytes),
            )

        for table_name, col_name, data_type, not_null in cur.execute(COLUMNS_SQL):
            references = None if col_name == "id" else JOIN_TARGETS.get(col_name)
            tables[table_name].columns.append(
                Column(
                    name=col_name,
                    data_type=data_type,
                    not_null=bool(not_null),
                    references=references,
                )
            )

        for row in cur.execute(STATS_SQL):
            table_name, col_name, n_distinct, null_frac, avg_width, corr, mcv, mcf = row
            table = tables[table_name]
            column = next(c for c in table.columns if c.name == col_name)
            nd = float(n_distinct)
            if nd < 0:  # pg_stats stores -(distinct / rows) when it scales with the table
                nd = -nd * table.rows
            values: list[str] = mcv or []
            freqs: list[float] = mcf or []
            column.stats = ColumnStats(
                n_distinct=round(nd),
                null_frac=float(null_frac),
                avg_width=int(avg_width),
                correlation=None if corr is None else float(corr),
                most_common=[
                    CommonValue(value=v, frequency=f)
                    for v, f in zip(values[:MCV_LIMIT], freqs[:MCV_LIMIT], strict=True)
                ],
            )

        for table_name, index_name, definition, is_primary, size in cur.execute(INDEXES_SQL):
            tables[table_name].indexes.append(
                Index(
                    name=index_name,
                    definition=definition,
                    is_primary=bool(is_primary),
                    size_bytes=int(size),
                )
            )
    return tables


def fetch_lookup_values(conn: psycopg.Connection[TupleRow], tables: dict[str, Table]) -> None:
    """Store the id -> label content of small two-column dimension tables."""
    with conn.cursor() as cur:
        for table in tables.values():
            labels = [c.name for c in table.columns if c.name != "id"]
            if table.rows > LOOKUP_MAX_ROWS or len(labels) != 1:
                continue
            query = sql.SQL("SELECT id, {} FROM {} ORDER BY id").format(
                sql.Identifier(labels[0]), sql.Identifier(table.name)
            )
            table.lookup_values = {int(i): str(v) for i, v in cur.execute(query)}


def fetch_exact_stats(conn: psycopg.Connection[TupleRow], tables: dict[str, Table]) -> None:
    """Compute exact distinct counts and null fractions (one full scan per table).

    This reads the tables but does not touch pg_stats, so the optimizer keeps the statistics
    the experiments run with.
    """
    with conn.cursor() as cur:
        cur.execute("SET work_mem = '256MB'")
        for table in sorted(tables.values(), key=lambda t: t.rows):
            columns = [c for c in table.columns if c.name != "id"]
            if not columns:
                continue
            aggregates: list[sql.Composable] = [sql.SQL("count(*)")]
            for c in columns:
                ident = sql.Identifier(c.name)
                aggregates += [
                    sql.SQL("count(DISTINCT {})").format(ident),
                    sql.SQL("count({})").format(ident),
                ]
            query = sql.SQL("SELECT {} FROM {}").format(
                sql.SQL(", ").join(aggregates), sql.Identifier(table.name)
            )
            start = time.monotonic()
            row = cur.execute(query).fetchone()
            assert row is not None
            total = int(row[0])
            for i, c in enumerate(columns):
                c.exact_distinct = int(row[1 + 2 * i])
                non_null = int(row[2 + 2 * i])
                c.exact_null_frac = 1 - non_null / total if total else 0.0
            elapsed = time.monotonic() - start
            print(f"  exact stats {table.name}: {elapsed:.1f}s", file=sys.stderr)


def is_text(column: Column) -> bool:
    return column.data_type == "text" or column.data_type.startswith("character")


def fetch_value_lengths(conn: psycopg.Connection[TupleRow], tables: dict[str, Table]) -> None:
    """Measure the longest value of each text column and count the values too long for a B-tree.

    This is a hard constraint, not a statistic: it is given to every LLM, whatever the statistics
    variant, so that no model is penalized for ignoring a limit it could not see.
    """
    with conn.cursor() as cur:
        for table in sorted(tables.values(), key=lambda t: t.rows):
            columns = [c for c in table.columns if is_text(c)]
            if not columns:
                continue
            aggregates: list[sql.Composable] = []
            for c in columns:
                ident = sql.Identifier(c.name)
                aggregates += [
                    sql.SQL("max(octet_length({}))").format(ident),
                    sql.SQL("count(*) FILTER (WHERE pg_column_size({}) > {})").format(
                        ident, sql.Literal(BTREE_MAX_ENTRY_BYTES)
                    ),
                ]
            query = sql.SQL("SELECT {} FROM {}").format(
                sql.SQL(", ").join(aggregates), sql.Identifier(table.name)
            )
            start = time.monotonic()
            row = cur.execute(query).fetchone()
            assert row is not None
            for i, c in enumerate(columns):
                c.max_bytes = None if row[2 * i] is None else int(row[2 * i])
                c.too_long_for_btree = int(row[2 * i + 1])
            elapsed = time.monotonic() - start
            print(f"  value lengths {table.name}: {elapsed:.1f}s", file=sys.stderr)


def human_count(n: float) -> str:
    for threshold, suffix in ((1e9, "G"), (1e6, "M"), (1e3, "k")):
        if n >= threshold:
            return f"{n / threshold:.1f}{suffix}"
    return f"{n:.0f}"


def human_bytes(n: int) -> str:
    size = float(n)
    for unit in ("B", "kB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def shorten(value: str) -> str:
    value = value.replace("\n", " ")
    if len(value) > MCV_VALUE_MAX_CHARS:
        return value[: MCV_VALUE_MAX_CHARS - 1] + "…"
    return value


def label_suffix(value: str, labels: dict[int, str]) -> str:
    """Name the label behind a dimension-table id, e.g. '16' -> '16'=countries."""
    if value.isdigit() and int(value) in labels:
        return f"={labels[int(value)]}"
    return ""


def format_column(
    column: Column, table_rows: int, labels: dict[str, dict[int, str]], exact: bool
) -> str:
    parts = [f"  - {column.name} {column.data_type}"]
    if column.not_null:
        parts.append("NOT NULL")
    if column.name == "id":
        parts.append("PRIMARY KEY")
    if column.references:
        parts.append(f"-> {column.references}")
    if column.max_bytes is not None:
        parts.append(f"| max {human_bytes(column.max_bytes)}")
    if column.too_long_for_btree:
        parts.append(
            f"| NOT INDEXABLE: {column.too_long_for_btree} values exceed the B-tree entry limit"
        )
    stats = column.stats
    if stats is not None and column.name != "id":
        if exact and column.exact_distinct is not None:
            details = [
                f"distinct={human_count(column.exact_distinct)}"
                f" (pg_stats est. {human_count(stats.n_distinct)})"
            ]
        else:
            details = [f"distinct≈{human_count(stats.n_distinct)} (pg_stats est.)"]
        null_frac = stats.null_frac
        if exact and column.exact_null_frac is not None:
            null_frac = column.exact_null_frac
        if null_frac >= 0.005:
            details.append(f"null={null_frac:.0%}")
        if stats.correlation is not None:
            details.append(f"corr={stats.correlation:.2f}")
        # Only frequent values help judge selectivity; rare ones are noise for the prompt.
        frequent = [mc for mc in stats.most_common if mc.frequency >= MCV_MIN_FREQUENCY]
        if frequent and table_rows > 0:
            target = labels.get((column.references or "").split(".")[0], {})
            top = ", ".join(
                f"{shorten(mc.value)!r}{label_suffix(mc.value, target)} {mc.frequency:.1%}"
                for mc in frequent
            )
            details.append(f"top: {top}")
        parts.append("| " + " | ".join(details))
    return " ".join(parts)


def render_markdown(tables: dict[str, Table], *, exact: bool) -> str:
    ordered = sorted(tables.values(), key=lambda t: t.rows, reverse=True)
    labels = {t.name: t.lookup_values for t in ordered if t.lookup_values is not None}
    total_rows = sum(t.rows for t in ordered)
    total_bytes = sum(t.data_bytes for t in ordered)
    lines = [
        "# JOB / IMDb database: schema and statistics (PostgreSQL 16)",
        "",
        f"{len(ordered)} tables, {human_count(total_rows)} rows, "
        f"{human_bytes(total_bytes)} of table data. Read-only analytical workload.",
        "Existing indexes: primary keys on every `id` column only (no secondary index).",
        "No foreign key is declared; `-> table.id` marks the column each join key refers to.",
        *(
            [
                "`distinct` is the exact number of distinct values; `pg_stats est.` is the",
                "PostgreSQL planner estimate from sampling, which the optimizer actually uses and",
                "which can be far off. `null` is the exact share of NULLs.",
            ]
            if exact
            else [
                "All statistics are PostgreSQL planner estimates from sampling (pg_stats):",
                "`distinct` is the estimated number of distinct values, `null` the share of NULLs.",
            ]
        ),
        "`corr` is the correlation between column order and physical row order, `top` the most",
        "common values with their frequency (planner statistics). Small dimension tables are",
        "listed with their full content.",
        "`max` is the longest value of a text column. A B-tree index entry cannot exceed",
        f"{BTREE_MAX_ENTRY_BYTES} bytes: CREATE INDEX fails on a column marked `NOT INDEXABLE`,",
        "alone or with other columns.",
        "",
    ]
    for table in ordered:
        rows = f"{table.rows:,}".replace(",", " ")
        lines.append(f"## {table.name} ({rows} rows, {human_bytes(table.data_bytes)})")
        if table.lookup_values is not None:
            label = next(c.name for c in table.columns if c.name != "id")
            content = ", ".join(f"{i}={v!r}" for i, v in table.lookup_values.items())
            lines.append(f"  - id integer NOT NULL PRIMARY KEY, {label}: {content}")
        else:
            lines.extend(format_column(c, table.rows, labels, exact) for c in table.columns)
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=CONTEXT_DIR,
        help="output directory (default: context/ at the repository root)",
    )
    parser.add_argument(
        "--no-exact",
        action="store_true",
        help="skip the exact COUNT(DISTINCT) pass (several minutes on the full dataset)",
    )
    args = parser.parse_args()
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    with connect() as conn:
        tables = fetch_tables(conn)
        fetch_lookup_values(conn, tables)
        fetch_value_lengths(conn, tables)
        if not args.no_exact:
            fetch_exact_stats(conn, tables)

    json_path = out_dir / "schema_stats.json"
    md_path = out_dir / "schema_stats.md"
    pgstats_path = out_dir / "schema_stats_pgstats.md"
    payload = {"tables": [asdict(t) for t in tables.values()]}
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    pgstats_path.write_text(render_markdown(tables, exact=False))
    markdown = render_markdown(tables, exact=not args.no_exact)
    md_path.write_text(markdown)

    n_columns = sum(len(t.columns) for t in tables.values())
    n_joins = sum(1 for t in tables.values() for c in t.columns if c.references)
    print(f"{len(tables)} tables, {n_columns} columns, {n_joins} join keys")
    print(f"wrote {json_path}, {md_path} (~{len(markdown) // 4:,} tokens) and {pgstats_path}")


if __name__ == "__main__":
    main()
