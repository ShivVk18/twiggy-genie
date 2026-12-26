# Twiggy Genie backend

The food ordering API. Phase 1 covers project setup, database tables, seeding and `GET /health`.

You need [uv](https://docs.astral.sh/uv/) and either Docker or a Neon account. Run every command from this `backend/` folder.

## Setup with Docker

```sh
uv sync
cp .env.example .env              # skip if you already have .env
docker compose up -d --wait       # Postgres 16 on port 5433
uv run alembic upgrade head       # create the tables
uv run python -m app.seed         # load 120 restaurants and 3,000 dishes
uv run uvicorn app.main:app --reload
```

Open <http://localhost:8000/health>. You should see `{"status":"ok"}`.

The port is 5433 so it does not clash with a Postgres already running on 5432. `docker compose down` stops the database and keeps its data. Adding `-v` deletes the data.

## Setup with Neon

1. Create a project on [Neon](https://neon.tech) and copy its connection string. The pooled and direct strings should both work.
2. Put it in `.env`, unchanged:

   ```
   DATABASE_URL=postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require
   ```

3. Run the same commands, without Docker:

   ```sh
   uv sync
   uv run alembic upgrade head
   uv run python -m app.seed
   uv run uvicorn app.main:app --reload
   ```

## Tests

```sh
uv run pytest
uv run ruff check .
```

Tests use `TEST_DATABASE_URL` and create that database if it is missing. **They drop every table in it**, so they refuse to run unless its name ends in `_test`. Use the Docker database for tests even if the app uses Neon.

## Changing a table

Edit `app/models.py`, then:

```sh
uv run alembic revision --autogenerate --rev-id 0002 -m "what changed"
uv run alembic upgrade head
```

Read the generated file before you run it. A test fails if the models and migrations do not match.

## Rules

- Business rules go in `app/services`. API routes and MCP tools only call services.
- Identify dishes by `id`. Names repeat inside one menu.
- `restaurants.description` is untrusted text, and some rows contain prompt injections. Never send it to an LLM.
- Use `datetime.now(timezone.utc)` (or `datetime.now(UTC)`, the same thing) for every timestamp.

## If something fails

| Message | Cause |
| --- | --- |
| `database_url Field required` | `.env` is missing or has no `DATABASE_URL` |
| `connection refused` | The database is not running: `docker compose up -d --wait` |
| `relation "restaurants" does not exist` | The tables are missing: `uv run alembic upgrade head` |
| `Seed failed: dishes.json row ... is not valid` | That row in the data file is wrong. Nothing was saved |
