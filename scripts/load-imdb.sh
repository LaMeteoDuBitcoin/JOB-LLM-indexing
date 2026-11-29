#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
data_dir="$repo_root/data/imdb"

if [[ ! -f "$data_dir/title.csv" ]]; then
  echo "IMDb CSV files not found in $data_dir. Download and extract imdb.tgz first." >&2
  exit 1
fi

cd "$repo_root"

if ! docker compose exec -T postgres pg_isready -U job -d imdbload >/dev/null; then
  echo "PostgreSQL is not ready. Start it with: docker compose up -d --wait" >&2
  exit 1
fi

docker compose exec -T postgres psql -U job -d imdbload -v ON_ERROR_STOP=1 < schema.sql

for csv in "$data_dir"/*.csv; do
  [[ -f "$csv" ]] || continue
  filename="${csv##*/}"
  table="${filename%.csv}"
  echo "Importing $filename"
  docker compose exec -T postgres psql -U job -d imdbload -v ON_ERROR_STOP=1 <<SQL
COPY "$table" FROM '/imdb/$filename' WITH (FORMAT csv, ESCAPE '\');
SQL
done

docker compose exec -T postgres psql -U job -d imdbload -v ON_ERROR_STOP=1 < fkindexes.sql
docker compose exec -T postgres psql -U job -d imdbload -v ON_ERROR_STOP=1 -c 'ANALYZE;'

echo "IMDb data, indexes, and statistics are ready."
