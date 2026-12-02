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
`--no-exact`) without altering `pg_stats`. The JOB schema declares no foreign keys,
so join relations come from a mapping in the script. Override the connection with the usual
`PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD` and `PGDATABASE` variables.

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
(environ 2 minutes ; option `--no-exact` pour l’éviter) sans modifier `pg_stats`. Le schéma JOB ne déclare aucune
clé étrangère : les relations de jointure viennent d’une table de correspondance dans le script.
La connexion se configure avec les variables habituelles `PGHOST`, `PGPORT`, `PGUSER`,
`PGPASSWORD` et `PGDATABASE`.

Vérifiez la qualité du code avant de committer :

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy
```
