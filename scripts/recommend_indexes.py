"""Ask an LLM for an index configuration for the JOB workload, under an index-count budget.

The prompt contains the database context exported by ``export_context.py`` and the 113 benchmark
queries. The answer is a structured list of B-tree indexes, validated against the schema and
written as:

- ``configs/llm/<run>.sql``: the ``CREATE INDEX`` statements, ready for ``benchmark.py``;
- ``output/llm/<run>.json``: the prompt settings, the raw answer with rationales and token usage.

Backends:

- ``claude-cli`` (default): Claude Code in print mode (``claude -p``), billed to the Claude
  subscription it is logged in with; tools are disabled and the default system prompt replaced;
- ``ollama``: a local model served by Ollama, free;
- ``api``: the Anthropic API through the SDK, billed per token to ``ANTHROPIC_API_KEY``.

``--dry-run`` writes the prompt to ``output/llm/<run>.prompt.md`` without calling any model.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import UTC, datetime
from typing import Literal, NoReturn

from pydantic import BaseModel, Field, ValidationError

from db import CONTEXT_DIR, OUTPUT_DIR, REPO_ROOT, load_queries

Effort = Literal["low", "medium", "high", "xhigh", "max"]

DEFAULT_MODELS = {
    "claude-cli": "claude-sonnet-5-5",
    "ollama": "qwen2.5-coder:7b",
    "api": "claude-sonnet-5-5",
}
OLLAMA_URL = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
CALL_TIMEOUT_S = 3600
CONFIG_DIR = REPO_ROOT / "configs" / "llm"
LLM_OUTPUT_DIR = OUTPUT_DIR / "llm"
CONTEXT_FILES = {
    "exact": CONTEXT_DIR / "schema_stats.md",
    "pgstats": CONTEXT_DIR / "schema_stats_pgstats.md",
}
MAX_IDENTIFIER = 63  # PostgreSQL NAMEDATALEN - 1

SYSTEM_PROMPT = """\
You are an expert PostgreSQL performance engineer. You select secondary indexes for analytical \
workloads by reasoning about selectivity, join methods and how the PostgreSQL 16 planner uses \
B-tree indexes (index scans, bitmap scans, index-only scans, nested-loop inner index lookups)."""

TASK_TEMPLATE = """\
<database>
{context}
</database>

<workload>
{workload}
</workload>

Recommend at most {budget} secondary B-tree indexes for this database that minimize the total \
execution time of the workload above: the sum of the execution times of all {n_queries} queries, \
each executed once, on PostgreSQL 16 with its default configuration.

Rules:
- Each index is a plain B-tree on one or more columns of one table; column order matters. No \
expression indexes, partial indexes, INCLUDE clauses or other index types.
- Primary keys on every `id` column already exist; do not propose them again.
- The workload is read-only, so indexes have no maintenance cost; the only limit is the budget of \
{budget} indexes. Fewer indexes are fine if more would not help.
- Use only tables and columns that exist in the schema above.
- A B-tree index entry cannot exceed 2704 bytes: an index on a column marked `NOT INDEXABLE` \
cannot be built and is wasted.

For each index, give the table, the ordered columns, the names of the queries it should speed up \
(e.g. "1a") and a short rationale. Then summarize your overall strategy in a few sentences."""


class IndexRecommendation(BaseModel):
    table: str
    columns: list[str]
    queries: list[str] = Field(description="Benchmark queries expected to benefit, e.g. '1a'.")
    rationale: str


class Recommendation(BaseModel):
    indexes: list[IndexRecommendation]
    strategy: str


class BackendError(Exception):
    """The model call failed or returned no usable answer; ``meta`` keeps what came back."""

    def __init__(self, message: str, meta: dict[str, object]) -> None:
        super().__init__(message)
        self.meta = meta


def load_schema() -> dict[str, set[str]]:
    """Tables and their columns, from the JSON export."""
    data = json.loads((CONTEXT_DIR / "schema_stats.json").read_text())
    return {t["name"]: {c["name"] for c in t["columns"]} for t in data["tables"]}


def build_prompt(stats: str, budget: int, query_names: list[str] | None) -> tuple[str, int]:
    context = CONTEXT_FILES[stats].read_text().strip()
    queries = load_queries(query_names)
    # One line per query: whitespace carries no meaning and costs tokens (local context is small).
    workload = "\n".join(f"-- {name}\n{' '.join(sql.split())}" for name, sql in queries.items())
    task = TASK_TEMPLATE.format(
        context=context, workload=workload, budget=budget, n_queries=len(queries)
    )
    return task, len(queries)


def validate(rec: Recommendation, schema: dict[str, set[str]], budget: int) -> list[str]:
    """Return the problems that make the recommendation unusable (empty list when valid)."""
    errors: list[str] = []
    if len(rec.indexes) > budget:
        errors.append(f"{len(rec.indexes)} indexes proposed, budget is {budget}")
    seen: set[tuple[str, tuple[str, ...]]] = set()
    for i, idx in enumerate(rec.indexes, start=1):
        label = f"index {i} ({idx.table}({', '.join(idx.columns)}))"
        if idx.table not in schema:
            errors.append(f"{label}: unknown table")
            continue
        if not idx.columns:
            errors.append(f"{label}: no column")
        unknown = [c for c in idx.columns if c not in schema[idx.table]]
        if unknown:
            errors.append(f"{label}: unknown columns {unknown}")
        if len(set(idx.columns)) != len(idx.columns):
            errors.append(f"{label}: repeated column")
        if idx.columns == ["id"]:
            errors.append(f"{label}: duplicates the primary key")
        key = (idx.table, tuple(idx.columns))
        if key in seen:
            errors.append(f"{label}: duplicate index")
        seen.add(key)
    return errors


def index_name(table: str, columns: list[str], used: set[str]) -> str:
    base = re.sub(r"[^a-z0-9_]", "_", f"llm_{table}_{'_'.join(columns)}".lower())[:MAX_IDENTIFIER]
    name, n = base, 2
    while name in used:
        suffix = f"_{n}"
        name, n = base[: MAX_IDENTIFIER - len(suffix)] + suffix, n + 1
    used.add(name)
    return name


def render_sql(rec: Recommendation, header: str) -> str:
    lines = [f"-- {line}" if line else "--" for line in header.splitlines()]
    used: set[str] = set()
    for idx in rec.indexes:
        name = index_name(idx.table, idx.columns, used)
        lines.append(f"-- queries: {', '.join(idx.queries)}")
        lines.append(f"CREATE INDEX {name} ON {idx.table} ({', '.join(idx.columns)});")
    return "\n".join(lines) + "\n"


def call_claude_cli(model: str, effort: Effort, task: str) -> tuple[object, dict[str, object]]:
    """Run ``claude -p`` with the subscription login, no tools, in an empty directory."""
    command = [
        "claude",
        "-p",
        "--model",
        model,
        "--effort",
        effort,
        "--system-prompt",
        SYSTEM_PROMPT,
        "--tools",
        "",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--output-format",
        "json",
        "--json-schema",
        json.dumps(Recommendation.model_json_schema()),
    ]
    # Without this, an exported API key would take precedence over the subscription and be billed.
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    # An empty working directory keeps the repository (CLAUDE.md, fkindexes.sql...) out of reach.
    with tempfile.TemporaryDirectory() as workdir:
        proc = subprocess.run(
            command,
            input=task,
            capture_output=True,
            text=True,
            cwd=workdir,
            env=env,
            timeout=CALL_TIMEOUT_S,
            check=False,
        )
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        meta: dict[str, object] = {"stdout": proc.stdout[-2000:], "stderr": proc.stderr[-2000:]}
        raise BackendError(f"claude -p exited with {proc.returncode}", meta) from exc
    meta = {
        "session_id": out.get("session_id"),
        "duration_seconds": round(out.get("duration_ms", 0) / 1000, 1),
        "num_turns": out.get("num_turns"),
        "usage": out.get("usage"),
        # List-price equivalent reported by Claude Code; not billed under a subscription.
        "equivalent_api_cost_usd": out.get("total_cost_usd"),
    }
    if out.get("is_error") or out.get("structured_output") is None:
        meta["result"] = out.get("result")
        raise BackendError(f"claude -p failed: {out.get('subtype')}", meta)
    return out["structured_output"], meta


def call_ollama(model: str, task: str, num_ctx: int) -> tuple[object, dict[str, object]]:
    """Ask a local Ollama model, constraining the answer to the JSON schema."""
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": task},
        ],
        "format": Recommendation.model_json_schema(),
        "stream": False,
        # Ollama silently truncates prompts longer than num_ctx; temperature 0 for repeatability.
        "options": {"num_ctx": num_ctx, "temperature": 0},
    }
    request = urllib.request.Request(
        f"{OLLAMA_URL}/api/chat",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    start = time.monotonic()
    with urllib.request.urlopen(request, timeout=CALL_TIMEOUT_S) as response:
        out = json.loads(response.read())
    prompt_tokens = int(out.get("prompt_eval_count", 0))
    output_tokens = int(out.get("eval_count", 0))
    meta: dict[str, object] = {
        "duration_seconds": round(time.monotonic() - start, 1),
        "num_ctx": num_ctx,
        "usage": {"input_tokens": prompt_tokens, "output_tokens": output_tokens},
    }
    if prompt_tokens + output_tokens >= num_ctx:
        meta["result"] = out["message"]["content"]
        raise BackendError(
            f"context window full ({prompt_tokens} + {output_tokens} >= num_ctx {num_ctx}): "
            "the prompt was probably truncated",
            meta,
        )
    try:
        return json.loads(out["message"]["content"]), meta
    except json.JSONDecodeError as exc:
        meta["result"] = out["message"]["content"]
        raise BackendError("Ollama answer is not valid JSON", meta) from exc


def call_api(model: str, effort: Effort, task: str) -> tuple[object, dict[str, object]]:
    """Anthropic API (billed per token): streaming, adaptive thinking, server-side fallback."""
    import anthropic  # only needed for this backend

    client = anthropic.Anthropic()
    with client.beta.messages.stream(
        model=model,
        max_tokens=64000,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": task}],
        thinking={"type": "adaptive", "display": "summarized"},
        output_config={"effort": effort},
        output_format=Recommendation,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    ) as stream:
        message = stream.get_final_message()

    thinking = "\n\n".join(b.thinking for b in message.content if b.type == "thinking")
    meta: dict[str, object] = {
        "request_id": message._request_id,
        "served_by": message.model,
        "stop_reason": message.stop_reason,
        "usage": message.usage.model_dump(mode="json", exclude_none=True),
        "thinking_summary": thinking,
    }
    if message.stop_reason == "refusal":
        raise BackendError(f"model refused: {message.stop_details}", meta)
    if message.stop_reason == "max_tokens":
        raise BackendError("answer truncated (max_tokens reached)", meta)
    if message.parsed_output is None:
        raise BackendError("no structured output in the answer", meta)
    return message.parsed_output.model_dump(), meta


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--backend", choices=sorted(DEFAULT_MODELS), default="claude-cli")
    parser.add_argument("--model", help="default: claude-sonnet-5-5, or qwen2.5-coder:7b (ollama)")
    parser.add_argument("--budget", type=int, default=20, help="maximum number of indexes")
    parser.add_argument(
        "--stats",
        choices=sorted(CONTEXT_FILES),
        default="exact",
        help="context variant: exact statistics + pg_stats (default) or pg_stats only",
    )
    parser.add_argument(
        "--effort",
        choices=["low", "medium", "high", "xhigh", "max"],
        default="high",
        help="Claude effort level (ignored by ollama)",
    )
    parser.add_argument("--num-ctx", type=int, default=32768, help="Ollama context window")
    parser.add_argument("--queries", help="comma-separated subset of queries (default: all)")
    parser.add_argument("--run-name", help="output file stem (default: timestamp_backend_model)")
    parser.add_argument("--dry-run", action="store_true", help="write the prompt, call no model")
    args = parser.parse_args()

    model: str = args.model or DEFAULT_MODELS[args.backend]
    query_names = args.queries.split(",") if args.queries else None
    task, n_queries = build_prompt(args.stats, args.budget, query_names)
    started = datetime.now(UTC)
    model_slug = re.sub(r"[^A-Za-z0-9.-]", "-", model)
    run = args.run_name or (
        f"{started:%Y%m%d-%H%M%S}_{args.backend}_{model_slug}_{args.stats}_b{args.budget}"
    )
    LLM_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    if args.dry_run:
        prompt_path = LLM_OUTPUT_DIR / f"{run}.prompt.md"
        prompt_path.write_text(f"<system>\n{SYSTEM_PROMPT}\n</system>\n\n{task}\n")
        print(f"{n_queries} queries, ~{len(task) // 4:,} tokens; prompt written to {prompt_path}")
        return

    record: dict[str, object] = {
        "run": run,
        "created_at": started.isoformat(),
        "backend": args.backend,
        "model": model,
        "effort": None if args.backend == "ollama" else args.effort,
        "stats": args.stats,
        "budget": args.budget,
        "queries": n_queries,
    }
    json_path = LLM_OUTPUT_DIR / f"{run}.json"

    def fail(message: str, details: list[str] | None = None) -> NoReturn:
        record.update(valid=False, errors=[message, *(details or [])])
        json_path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
        print(message, *(details or []), f"(details in {json_path})", sep="\n  ", file=sys.stderr)
        raise SystemExit(1)

    print(f"asking {model} via {args.backend} (stats {args.stats})...", file=sys.stderr)
    try:
        if args.backend == "claude-cli":
            payload, meta = call_claude_cli(model, args.effort, task)
        elif args.backend == "ollama":
            payload, meta = call_ollama(model, task, args.num_ctx)
        else:
            payload, meta = call_api(model, args.effort, task)
    except BackendError as exc:
        record.update(exc.meta)
        fail(str(exc))
    record.update(meta)
    record["answer"] = payload

    try:
        rec = Recommendation.model_validate(payload)
    except ValidationError as exc:
        fail("answer does not match the expected format", [str(exc)])
    errors = validate(rec, load_schema(), args.budget)
    if errors:
        fail("invalid recommendation, no SQL written", errors)

    record.update(valid=True, errors=[])
    json_path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    sql_path = CONFIG_DIR / f"{run}.sql"
    header = (
        f"Generated by scripts/recommend_indexes.py on {started:%Y-%m-%d %H:%M} UTC\n"
        f"backend={args.backend} model={model} effort={record['effort']} "
        f"stats={args.stats} budget={args.budget}\n\nStrategy: {rec.strategy}\n"
    )
    sql_path.write_text(render_sql(rec, header))
    print(f"{len(rec.indexes)} indexes written to {sql_path} (answer in {json_path})")


if __name__ == "__main__":
    main()
