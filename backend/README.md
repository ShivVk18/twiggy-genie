# Twiggy Genie backend

The food ordering API. So far it has accounts, search, menus, carts, orders and an order simulator.

You need [uv](https://docs.astral.sh/uv/) and either Docker or a Neon account. Run every command from this `backend/` folder.

## Setup with Docker

```sh
uv sync
cp .env.example .env              # skip if you already have .env
docker compose up -d --wait       # Postgres 18 on port 5433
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

## Get a test token

One call creates a new user with this profile and returns a token that works for 24 hours. No login is needed.

```sh
curl -X POST http://localhost:8000/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
# {"token":"twg_..."}

curl http://localhost:8000/api/me -H 'Authorization: Bearer twg_...'
```

- `diet`: `jain`, `veg`, `eggetarian` or `nonveg`
- `allergens`: `peanut`, `tree_nut`, `dairy`, `gluten`, `soy`, `egg`, `shellfish`. Leave it out for none.
- `city`: `Bengaluru`, `Mumbai`, `Delhi`, `Hyderabad`, `Chennai` or `Pune`
- `budget`: in rupees, 500 if left out

All endpoints are listed at <http://localhost:8000/docs>.

## Order something

With a test token in `T`:

```sh
A="Authorization: Bearer $T"; J='Content-Type: application/json'; B=http://localhost:8000/api

curl "$B/search?query=dosas&veg_only=true&max_price=300&exclude_allergens=peanut" -H "$A"
curl $B/cart/items -H "$A" -H "$J" -d '{"dish_id": "D0001", "quantity": 2}'
curl -X POST $B/orders/preview -H "$A"                               # the bill and a confirmation_id
curl $B/orders -H "$A" -H "$J" -d '{"confirmation_id": "cnf_..."}'   # places the order
curl $B/orders/ORDER_ID -H "$A"                                      # status and history
```

- To exclude several allergens, repeat the parameter: `exclude_allergens=peanut&exclude_allergens=dairy`.
- `limit` counts dishes: 20 by default, 100 at most. `total_dishes` is the full number found.
- A confirmation works once, for 10 minutes, and only while the cart, prices and address stay the same.
- Errors look like `{"code": "RESTAURANT_CLOSED", "message": "..."}`. Every code is in `app/services/errors.py`.

## The order simulator

While the app runs, it moves each order from PLACED to ACCEPTED, PREPARING, OUT_FOR_DELIVERY and DELIVERED, 20 seconds apart. Change that with `SIM_STEP_SECONDS`. After a restart it continues where it stopped.

It checks the database every second. Neon counts that as activity, so its compute stays awake while the app is running.

## Running behind a proxy

Failed logins are limited to 5 per email and 30 in total from one IP address, every 15 minutes. Behind a hosting proxy every visitor appears to have the proxy's IP, so they would share one limit. Set `FORWARDED_ALLOW_IPS` to your proxy's address so uvicorn uses the visitor's real IP. Use `*` only if the app cannot be reached except through the proxy.

## Tests

```sh
uv run pytest
uv run ruff check .
```

Tests use `TEST_DATABASE_URL` and create that database if it is missing. **They drop every table in it**, so they refuse to run unless its name ends in `_test`. Use the Docker database for tests even if the app uses Neon.

## Changing a table

Edit `app/models.py`, then:

```sh
uv run alembic revision --autogenerate --rev-id 0004 -m "what changed"
uv run alembic upgrade head
```

Read the generated file before you run it: Alembic does not notice changed check constraints. A test fails if the models and migrations do not match.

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
| `column ... does not exist` | New code, old tables: `uv run alembic upgrade head` |
| `Seed failed: dishes.json row ... is not valid` | That row in the data file is wrong. Nothing was saved |
