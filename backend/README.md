# Twiggy Genie backend

The food ordering API. It has accounts, search, menus, carts, orders, an order simulator, and an MCP server so that AI assistants can use all of it.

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
- Placing an order above ₹2,000 answers `placed: false` with a new `confirmation_id`. Place it again with that one.
- Errors look like `{"code": "RESTAURANT_CLOSED", "message": "..."}`. Every code is in `app/services/errors.py`.

## Connect an AI assistant (MCP)

The MCP server is part of the same app, at `http://localhost:8000/mcp`. It needs a token in the `Authorization` header. Any of these works:

- a test token, from [Get a test token](#get-a-test-token): 24 hours
- an MCP token for a real account: 90 days, and you can revoke it. Create one with your login token:

  ```sh
  curl http://localhost:8000/api/me/tokens -H 'Authorization: Bearer YOUR_LOGIN_TOKEN' \
    -H 'Content-Type: application/json' -d '{"name": "Cursor"}'
  ```

Replace `YOUR_TOKEN` below. A token can order food as its user, so never commit one.

**MCP Inspector**, in the terminal:

```sh
npx @modelcontextprotocol/inspector --cli http://localhost:8000/mcp --transport http \
  --header "Authorization: Bearer YOUR_TOKEN" --method tools/list

npx @modelcontextprotocol/inspector --cli http://localhost:8000/mcp --transport http \
  --header "Authorization: Bearer YOUR_TOKEN" \
  --method tools/call --tool-name search_restaurants --tool-arg query=dosa limit=2
```

**Cursor**, in `~/.cursor/mcp.json`. Use that file, not one inside this repository, so the token is not committed:

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "http://localhost:8000/mcp",
      "headers": { "Authorization": "Bearer YOUR_TOKEN" }
    }
  }
}
```

**Claude Code**:

```sh
claude mcp add --transport http twiggy-genie http://localhost:8000/mcp \
  --header "Authorization: Bearer YOUR_TOKEN"
```

**Claude on the web and desktop**: this needs the deployed server, because Claude cannot reach your `localhost`. Add a custom connector with `https://YOUR_HOST/mcp`, and under Request headers set `Authorization` to `Bearer YOUR_TOKEN`. Request headers are in beta, so your account may not show them. This server has no OAuth sign-in.

### The tools

| Tool | Input |
| --- | --- |
| `search_restaurants` | all optional: `query`, `cuisine`, `veg_only`, `jain_only`, `max_price`, `min_rating`, `max_eta`, `min_spice`, `max_spice`, `exclude_allergens`, `limit` |
| `get_menu` | `restaurant_id` |
| `add_to_cart` | `dish_id`, `quantity` (1 if left out) |
| `view_cart` | none |
| `update_cart_item` | `dish_id`, `quantity` (0 removes) |
| `clear_cart` | none |
| `preview_order` | none |
| `place_order` | `confirmation_id` |
| `track_order` | `order_id` (the latest order if left out) |
| `cancel_order` | `order_id` |

- `place_order` can answer `placed: false`. No order exists then: ask the user again and use `next_confirmation_id`.
- A failed call reads `Error executing tool add_to_cart: DIFFERENT_RESTAURANT: ...`. The SDK adds the first part. The code and what to do next follow it.
- An input the tool does not have is an error, not ignored.

### When you deploy

Set `PUBLIC_HOST` (such as `api.example.com`, without `https://`) and `PUBLIC_URL` (such as `https://api.example.com`). Without `PUBLIC_HOST`, `/mcp` answers 421 to everyone.

## Guardrails

These rules are enforced in code, so no prompt, client or menu text can switch them off. There is no override.

| Rule | Enforced in |
| --- | --- |
| Diet: `jain` gets only Jain-friendly dishes, `veg` only veg, `eggetarian` veg and egg, `nonveg` everything | `check_dish` in `app/services/guardrails.py` |
| Allergies: any dish with one of the user's allergens is blocked | `check_dish` in `app/services/guardrails.py` |
| No diet set, or an unknown diet, dish type or allergen: blocked | `check_dish` in `app/services/guardrails.py` |
| Search leaves out blocked dishes and counts them; menus mark them | `app/services/search.py` |
| Adding a dish or changing its quantity runs the check | `app/services/cart.py` |
| Preview and place check every item again, using the profile as it is at that moment | `app/services/orders.py` |
| Every order needs a confirmation: one user, one use, 10 minutes, cart unchanged | `place_order` in `app/services/orders.py` |
| Above ₹2,000 (`SECOND_CONFIRMATION_ABOVE`), a second yes with a new id | `place_order` in `app/services/orders.py` |
| Over budget: a warning in the preview, never a block | `preview_order` in `app/services/orders.py` |
| The delivery address comes only from the profile | `delivery_address` in `app/services/cart.py` |
| Restaurant descriptions are never returned, and responses list their fields one by one | `app/schemas.py`, `app/services/search.py` |

Codes: `DIET_BLOCKED`, `ALLERGEN_BLOCKED`, `PROFILE_INCOMPLETE`. Each block is logged with the user id, dish id and code.

A test reads the source code and fails if anything new writes to a cart without calling the check.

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
uv run alembic revision --autogenerate --rev-id 0005 -m "what changed"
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
| `/mcp` answers 401 | The token is missing, wrong, expired or revoked |
| `/mcp` answers 421 | `PUBLIC_HOST` is not the host name in the URL |
| `/mcp` answers 403 | A web page called it from a site that is not `PUBLIC_URL` |
| `Seed failed: dishes.json row ... is not valid` | That row in the data file is wrong. Nothing was saved |
