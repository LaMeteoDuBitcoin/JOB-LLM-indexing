# Join Order Benchmark

This repository contains the **Join Order Benchmark** (JOB) queries from:
"[How Good Are Query Optimizers, Really?](https://www.vldb.org/pvldb/vol9/p204-leis.pdf)"
by Viktor Leis, Andrey Gubichev, Atanas Mirchev, Peter Boncz, Alfons Kemper, and Thomas Neumann,
PVLDB Volume 9, No. 3, 2015.

The queries assume the IMDb dataset used in the paper. The repository does not include that
dataset. The data from CWI is an outdated May 2013 snapshot and is intended for query-optimizer
experiments; see the [dataset notice](https://event.cwi.nl/da/job/readme.txt) and the
[IMDb terms and data](https://www.imdb.com/interfaces).

## Requirements

- Docker with Docker Compose v2
- A browser to download the dataset and an archive utility to extract it

On Windows, `scripts/load-imdb.sh` requires Bash and does not run directly in PowerShell or
Command Prompt. Install WSL and a Linux distribution (for example, Ubuntu) by running
`wsl --install` in PowerShell; restart if prompted. WSL is a Windows feature, but Docker is
installed separately: install Docker Desktop and enable your distribution under
**Settings > Resources > WSL Integration**. Run the commands below from the WSL terminal.
Keeping the repository inside the WSL filesystem is recommended for better performance.

## Start PostgreSQL and load the dataset

Run these commands from the repository root.

1. Manually download [`imdb.tgz` from CWI](https://event.cwi.nl/da/job/imdb.tgz). Create
   `data/imdb/` in the repository and extract the CSV files directly into that directory. For
   example, `data/imdb/title.csv` should exist. The dataset is large and is intentionally not
   tracked by Git.

2. Start PostgreSQL and wait until it is ready:

   ```sh
   docker volume create job-pgdata
   docker compose up -d --wait
   ```

3. Create the tables, import the CSV files, create the secondary indexes, and update statistics:

   ```sh
   bash scripts/load-imdb.sh
   ```

   Run this import script only once against a fresh database. It creates the tables from
   `schema.sql`, imports CSVs from `data/imdb/`, applies `fkindexes.sql`, and runs `ANALYZE`.

The local development connection settings are:

| Setting | Value |
| --- | --- |
| Host / port | `localhost:5432` |
| Database | `imdbload` |
| User | `job` |
| Password | `job` |

These credentials are for local development only. The Compose configuration binds PostgreSQL
to the local machine and persists database files in the Docker volume `job-pgdata`.

## Connect and run queries

Open an interactive `psql` session inside the container:

```sh
docker compose exec postgres psql -U job -d imdbload
```

Then run SQL statements, for example:

```sql
SELECT count(*) FROM title;
SELECT * FROM pg_stats WHERE schemaname = 'public' AND tablename = 'title';
```

Quit with `\q`. To run a benchmark query directly from the host:

```sh
docker compose exec -T postgres psql -U job -d imdbload < 1a.sql
```

Stop and restart PostgreSQL with `docker compose stop` and `docker compose start`. The data
remains in the named volume. **Do not run `docker compose down -v` unless you intend to delete
the database volume and all data in it.**

If you created the earlier `job-postgres` container manually, stop and remove that container
before the first `docker compose up -d --wait` to avoid a name/port conflict. The existing
`job-pgdata` volume is reused and should not be removed:

```sh
docker stop job-postgres
docker rm job-postgres
docker compose up -d --wait
```

## Export the schema and statistics for the LLM

The Python tooling uses [uv](https://docs.astral.sh/uv/). With PostgreSQL running and the data
loaded, install the dependencies and run the export:

```sh
uv sync
uv run scripts/export_context.py
```

It reads the catalog (tables, columns, row counts, sizes, `pg_stats`, indexes) without changing
the database and writes `context/schema_stats.json` (complete, structured) and
`context/schema_stats.md` (compact text for LLM prompts). Next to the `pg_stats` planner estimates,
it computes exact distinct counts and NULL fractions with full scans (about 2 minutes; skip with
`--no-exact`) without altering `pg_stats`. `context/schema_stats_pgstats.md` is the same text with
the `pg_stats` estimates only. Both files give the longest value of each text column and flag the
columns that cannot be B-tree indexed (values above the 2704-byte entry limit), so every LLM sees
this constraint. The JOB schema declares no foreign keys,
so join relations come from a mapping in the script. Override the connection with the usual
`PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD` and `PGDATABASE` variables.

## Ask an LLM for indexes

`scripts/recommend_indexes.py` sends the context and the 113 queries to an LLM and asks for at
most 20 B-tree indexes. Three backends are available:

- `claude-cli` (default): Claude Code in print mode (`claude -p`) with `claude-sonnet-5-5`, using
  the Claude subscription Claude Code is logged in with. Tools are disabled and the call runs in an
  empty directory, so the model only sees the prompt.
- `ollama`: a local model, free (default `qwen2.5-coder:7b`, install it with
  `ollama pull qwen2.5-coder:7b`). Stopping PostgreSQL (`docker compose stop`) frees memory.
- `api`: the Anthropic API, billed per token to `ANTHROPIC_API_KEY`.

```sh
uv run scripts/recommend_indexes.py --dry-run            # write the prompt only, no model call
uv run scripts/recommend_indexes.py                       # claude -p, exact statistics, budget 20
uv run scripts/recommend_indexes.py --stats pgstats       # pg_stats estimates only
uv run scripts/recommend_indexes.py --backend ollama      # local model
```

The answer (indexes, targeted queries, rationales, token usage) is saved in `output/llm/`, and the
validated configuration in `configs/llm/<run>.sql`. An answer with unknown tables or columns, or
more indexes than the budget, is rejected and no SQL is written.

## Benchmark an index configuration

`scripts/benchmark.py` drops every secondary index (primary keys are kept), creates the indexes of
the configuration, runs `ANALYZE`, then runs each query once to warm the cache and three timed
times (5-minute timeout). An index that cannot be built is reported and skipped. Results go to
`output/bench/<label>.csv` and `.json`.

```sh
uv run scripts/benchmark.py pk                            # primary keys only
uv run scripts/benchmark.py fkindexes.sql                 # JOB foreign-key indexes
uv run scripts/benchmark.py configs/llm/<run>.sql         # an LLM configuration
```

`output/` and `configs/` hold generated results and are not versioned (only their folders are).

## Compare the results

`scripts/compare.py` reads the benchmark summaries and compares them with a baseline
(`fkindexes` by default, else `pk`). The speedup of a query is baseline time / configuration time.
For each configuration it reports the total time, the total and geometric-mean speedups (the
geometric mean gives every query the same weight), the queries improved or regressed beyond ±10 %,
the timeouts, and the number, size, build time and failures of the indexes. It writes
`output/compare/summary.md`, `per_query.csv` and charts (`totals.png`, `speedups.png`,
`scatter_<label>.png`).

```sh
uv run scripts/compare.py                                 # every result in output/bench/
uv run scripts/compare.py pk fkindexes <label> --baseline pk
```

Check code quality before committing:

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy
```

## Version française

Ce dépôt contient les requêtes du **Join Order Benchmark** (JOB), issues de l’article
« [How Good Are Query Optimizers, Really?](https://www.vldb.org/pvldb/vol9/p204-leis.pdf) »
de Viktor Leis, Andrey Gubichev, Atanas Mirchev, Peter Boncz, Alfons Kemper et Thomas Neumann,
publié dans PVLDB, volume 9, numéro 3, en 2015.

Les requêtes utilisent le jeu de données IMDb de l’article. Il n’est pas inclus dans ce dépôt.
La version fournie par CWI est un instantané ancien de mai 2013, destiné aux expériences sur les
optimiseurs de requêtes. Consultez la [notice du jeu de données](https://event.cwi.nl/da/job/readme.txt)
et les [conditions et données IMDb](https://www.imdb.com/interfaces).

### Prérequis

- Docker avec Docker Compose v2
- Un navigateur pour télécharger le jeu de données et un outil pour extraire l’archive

Sous Windows, `scripts/load-imdb.sh` nécessite Bash et ne s’exécute pas directement dans
PowerShell ou l’invite de commandes. Installez WSL et une distribution Linux (par exemple,
Ubuntu) en lançant `wsl --install` dans PowerShell ; redémarrez si cela vous est demandé. WSL
est une fonctionnalité de Windows, mais Docker doit être installé séparément : installez Docker
Desktop et activez votre distribution dans **Settings > Resources > WSL Integration**. Exécutez
les commandes ci-dessous depuis le terminal WSL. Pour de meilleures performances, il est
recommandé de conserver le dépôt dans le système de fichiers WSL.

### Démarrer PostgreSQL et charger les données

Exécutez les commandes depuis la racine du dépôt.

1. Téléchargez manuellement [`imdb.tgz` depuis CWI](https://event.cwi.nl/da/job/imdb.tgz).
   Créez le dossier `data/imdb/` dans le dépôt et extrayez les fichiers CSV directement dedans.
   Par exemple, le fichier `data/imdb/title.csv` doit exister. Le jeu de données est volumineux
   et n’est volontairement pas suivi par Git.

2. Démarrez PostgreSQL et attendez qu’il soit prêt :

   ```sh
   docker volume create job-pgdata
   docker compose up -d --wait
   ```

3. Créez les tables, importez les CSV, créez les index secondaires et mettez à jour les
   statistiques :

   ```sh
   bash scripts/load-imdb.sh
   ```

   N’exécutez ce script d’import qu’une seule fois sur une base vierge. Il crée les tables à
   partir de `schema.sql`, importe les CSV de `data/imdb/`, applique `fkindexes.sql` puis lance
   `ANALYZE`.

Paramètres de connexion pour le développement local :

| Paramètre | Valeur |
| --- | --- |
| Hôte / port | `localhost:5432` |
| Base de données | `imdbload` |
| Utilisateur | `job` |
| Mot de passe | `job` |

Ces identifiants sont réservés au développement local. Compose limite l’accès à la machine
locale et conserve les données PostgreSQL dans le volume Docker `job-pgdata`.

### Se connecter et lancer des requêtes

Ouvrez une session interactive `psql` dans le conteneur :

```sh
docker compose exec postgres psql -U job -d imdbload
```

Vous pouvez ensuite saisir des requêtes SQL, par exemple :

```sql
SELECT count(*) FROM title;
SELECT * FROM pg_stats WHERE schemaname = 'public' AND tablename = 'title';
```

Quittez avec `\q`. Pour lancer directement une requête du benchmark depuis le dépôt :

```sh
docker compose exec -T postgres psql -U job -d imdbload < 1a.sql
```

Arrêtez puis redémarrez PostgreSQL avec `docker compose stop` et `docker compose start`. Les
données restent dans le volume nommé. **N’exécutez pas `docker compose down -v` sauf si vous
voulez supprimer le volume de la base et toutes les données qu’il contient.**

Si vous avez créé précédemment le conteneur `job-postgres` manuellement, arrêtez-le et
supprimez uniquement le conteneur avant le premier `docker compose up -d --wait` afin d’éviter
un conflit de nom ou de port. Le volume existant `job-pgdata` sera réutilisé : ne le supprimez
pas.

```sh
docker stop job-postgres
docker rm job-postgres
docker compose up -d --wait
```

### Exporter le schéma et les statistiques pour le LLM

Les outils Python utilisent [uv](https://docs.astral.sh/uv/). Une fois PostgreSQL démarré et les
données chargées, installez les dépendances puis lancez l’export :

```sh
uv sync
uv run scripts/export_context.py
```

Le script lit le catalogue (tables, colonnes, nombres de lignes, tailles, `pg_stats`, index) sans
modifier la base et écrit `context/schema_stats.json` (complet, structuré) et
`context/schema_stats.md` (texte compact pour les prompts du LLM). En plus des estimations de
`pg_stats`, il calcule le nombre exact de valeurs distinctes et la part de NULL par parcours complet
(environ 2 minutes ; option `--no-exact` pour l’éviter) sans modifier `pg_stats`.
`context/schema_stats_pgstats.md` contient le même texte avec les seules estimations de `pg_stats`.
Les deux fichiers donnent la plus longue valeur de chaque colonne texte et signalent les colonnes
impossibles à indexer en B-tree (valeurs au-delà de la limite de 2704 octets par entrée) : tous
les LLM voient donc cette contrainte. Le schéma JOB ne déclare aucune
clé étrangère : les relations de jointure viennent d’une table de correspondance dans le script.
La connexion se configure avec les variables habituelles `PGHOST`, `PGPORT`, `PGUSER`,
`PGPASSWORD` et `PGDATABASE`.

### Demander des index à un LLM

`scripts/recommend_indexes.py` envoie le contexte et les 113 requêtes à un LLM et demande au plus
20 index B-tree. Trois backends sont disponibles :

- `claude-cli` (par défaut) : Claude Code en mode non interactif (`claude -p`) avec
  `claude-sonnet-5-5`, via l’abonnement Claude connecté à Claude Code. Les outils sont désactivés
  et l’appel s’exécute dans un dossier vide : le modèle ne voit que le prompt.
- `ollama` : un modèle local, gratuit (par défaut `qwen2.5-coder:7b`, à installer avec
  `ollama pull qwen2.5-coder:7b`). Arrêter PostgreSQL (`docker compose stop`) libère de la mémoire.
- `api` : l’API Anthropic, facturée au token via `ANTHROPIC_API_KEY`.

```sh
uv run scripts/recommend_indexes.py --dry-run            # écrit seulement le prompt, sans appel
uv run scripts/recommend_indexes.py                       # claude -p, statistiques exactes, budget 20
uv run scripts/recommend_indexes.py --stats pgstats       # estimations pg_stats seulement
uv run scripts/recommend_indexes.py --backend ollama      # modèle local
```

La réponse (index, requêtes visées, justifications, tokens consommés) est enregistrée dans
`output/llm/`, et la configuration validée dans `configs/llm/<run>.sql`. Une réponse avec des
tables ou colonnes inconnues, ou plus d’index que le budget, est rejetée et aucun SQL n’est écrit.

### Mesurer une configuration d’index

`scripts/benchmark.py` supprime tous les index secondaires (les clés primaires sont conservées),
crée les index de la configuration, lance `ANALYZE`, puis exécute chaque requête une fois pour
chauffer le cache et trois fois chronométrées (délai maximal de 5 minutes). Un index impossible à
créer est signalé puis ignoré. Les résultats sont écrits dans `output/bench/<label>.csv` et `.json`.

```sh
uv run scripts/benchmark.py pk                            # clés primaires seulement
uv run scripts/benchmark.py fkindexes.sql                 # index de clés étrangères de JOB
uv run scripts/benchmark.py configs/llm/<run>.sql         # une configuration du LLM
```

`output/` et `configs/` contiennent des résultats générés et ne sont pas versionnés (seuls leurs
dossiers le sont).

### Comparer les résultats

`scripts/compare.py` lit les résumés des benchmarks et les compare à une référence (`fkindexes` par
défaut, sinon `pk`). L’accélération d’une requête vaut temps de référence / temps de la
configuration. Pour chaque configuration, il donne le temps total, l’accélération totale et sa
moyenne géométrique (qui donne le même poids à chaque requête), les requêtes accélérées ou ralenties
de plus de ±10 %, les timeouts, ainsi que le nombre, la taille, le temps de construction et les
échecs des index. Il écrit `output/compare/summary.md`, `per_query.csv` et des graphiques
(`totals.png`, `speedups.png`, `scatter_<label>.png`).

```sh
uv run scripts/compare.py                                 # tous les résultats de output/bench/
uv run scripts/compare.py pk fkindexes <label> --baseline pk
```

Vérifiez la qualité du code avant de committer :

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy
```
