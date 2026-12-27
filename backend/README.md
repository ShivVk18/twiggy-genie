# Twiggy Genie backend

Reference for developers. To set it up, deploy it, connect an assistant or see the eval results, start with [the main README](../README.md). How it works inside is in [ARCHITECTURE.md](../ARCHITECTURE.md).

Run every command from this `backend/` folder.

## Open the website

Build it once, and again after a change in `frontend/`:

```sh
cd ../frontend && npm install && npm run build && cd ../backend
uv run uvicorn app.main:app --reload --timeout-graceful-shutdown 5
```

| Address | Page |
| --- | --- |
| <http://localhost:8000/> | the landing page |
| <http://localhost:8000/chat> | the chat, with login and guest start |
| <http://localhost:8000/orders>, <http://localhost:8000/profile> | past orders, and the profile |

To work on the pages, run `npm run dev` in `frontend/` and open <http://localhost:5173/chat>. It sends `/api` to port 8000.

### How the browser stays logged in

`/api/web/signup`, `/login` and `/guest` put the token in a cookie and never in the answer.

- The cookie is `HttpOnly`, `Secure` and `SameSite=Lax`. For Safari on `http://localhost`, set `COOKIE_SECURE=false`.
- A request that changes something and uses the cookie must have our own `Origin` (`PUBLIC_URL`). Otherwise it gets a 403. On localhost any port is fine.
- The `Authorization` header works everywhere, as before, and wins over the cookie.
- `/mcp` accepts only the header.

## Order something

With a [test token](../README.md#get-a-test-token) in `T`:

```sh
A="Authorization: Bearer $T"; J='Content-Type: application/json'; B=http://localhost:8000/api

curl "$B/search?query=dosas&veg_only=true&max_price=300&exclude_allergens=peanut" -H "$A"
curl $B/cart/items -H "$A" -H "$J" -d '{"dish_id": "D0001", "quantity": 2}'
curl -X POST $B/orders/preview -H "$A"                               # the bill and a confirmation_id
curl $B/orders -H "$A" -H "$J" -d '{"confirmation_id": "cnf_..."}'   # places the order
curl $B/orders/ORDER_ID -H "$A"                                      # status and history

curl $B/orders/preview -H "$A" -H "$J" -d '{"deliver_at": "kal raat 8 baje"}'         # for later
curl $B/orders/ORDER_ID/new-time -H "$A" -H "$J" -d '{"deliver_at": "Sunday 1 pm"}'   # the bill to move it
```

- To exclude several allergens, repeat the parameter: `exclude_allergens=peanut&exclude_allergens=dairy`.
- `limit` counts dishes: 20 by default, 100 at most. `total_dishes` is the full number found.
- A confirmation works once, for 10 minutes, and only while the cart, prices and address stay the same.
- Placing an order above ₹2,000 answers `placed: false` with a new `confirmation_id`. Place it again with that one.
- Every error looks like `{"code": "RESTAURANT_CLOSED", "message": "Chaat Hub 1 is closed.", "detail": ...}`. `message` is a sentence for people. `detail` repeats it, or lists each wrong field for `INVALID_REQUEST`. The codes are in `app/services/errors.py`, and those of the API itself in `app/api/`.

## The MCP tools

| Tool | Input |
| --- | --- |
| `search_restaurants` | all optional: `query`, `cuisine`, `veg_only`, `jain_only`, `max_price`, `min_rating`, `max_eta`, `min_spice`, `max_spice`, `exclude_allergens`, `limit` |
| `list_restaurants` | `cuisine` (optional) |
| `get_menu` | `restaurant_id` |
| `add_to_cart` | `dish_id`, `quantity` (1 if left out), `exclude_allergens` (optional) |
| `view_cart` | none |
| `update_cart_item` | `dish_id`, `quantity` (0 removes) |
| `clear_cart` | none |
| `preview_order` | `deliver_at` (optional: right away if left out) |
| `preview_new_time` | `order_id`, `deliver_at` |
| `place_order` | `confirmation_id` |
| `track_order` | `order_id` (the latest order if left out) |
| `cancel_order` | `order_id` |
| `get_order_history` | none |
| `save_allergies` | `allergens` |

- `place_order` can answer `placed: false`. No order exists then: ask the user again and use `next_confirmation_id`.
- A failed call reads `Error executing tool add_to_cart: DIFFERENT_RESTAURANT: ...`. The SDK adds the first part. The code and what to do next follow it.
- An input the tool does not have is an error, not ignored.

## Chat with Genie

Genie is the AI agent. It needs a key for an AI model: put `GROQ_API_KEY` (from <https://console.groq.com/keys>) in `.env`, then restart the app.

With a test token in `T`:

```sh
curl -N http://localhost:8000/api/chat -H "Authorization: Bearer $T" \
  -H 'Content-Type: application/json' -d '{"message": "order something spicy under 300, no peanuts"}'
```

The answer is a stream of Server-Sent Events. The last one, `done`, has the `conversation_id`. Send it with the next message:

```sh
curl -N http://localhost:8000/api/chat -H "Authorization: Bearer $T" \
  -H 'Content-Type: application/json' -d '{"message": "yes", "conversation_id": "CONVERSATION_ID"}'
```

| Event | Data |
| --- | --- |
| `text` | `text`: the next part of the reply |
| `tool_start` | `id`, `tool`, `input`, and a `summary` to show the user |
| `tool_end` | the same `id` and `tool`, with `ok`, `code`, `summary`, `result` and `ms` |
| `cart` | the cart after a change |
| `preview` | items, total, time and address of an order that is not placed yet |
| `order_placed` | `order_id`, `total`, `status` (`PLACED` or `SCHEDULED`), `replaced_order_id` |
| `error` | `code`, `message` |
| `done` | `conversation_id`, `reply_id`, `awaiting_confirmation`, tokens, cost and time |

- `"confirm": true` with a message counts as a clear yes. It is for a "Place order" button. Show that button while `awaiting_confirmation` is true.
- `"deliver_at": "2026-12-28T20:00"`, or `"now"`, shows the bill again for that time without the AI model. It is for the "Now / Schedule" choice.
- The answer's `X-Conversation-Id` header has the id before the first event.
- `GET /api/chat/{conversation_id}` returns the saved messages, with each tool's input, result and time. `bill` says whether the last preview still fits the cart: `open`, `changed` or `expired`.
- Inputs and results never contain a token or a confirmation id.
- `GET /api/orders/{id}/events` streams each status until the order is delivered or cancelled.
- A second message while Genie is still answering gets a 409.

What each message took is saved on the user's row in `messages`: `input_tokens`, `output_tokens`, `cost_usd`, `model_call_count`, `tool_call_count` and `duration_ms`.

### What the code decides, not the AI

| Rule | Where |
| --- | --- |
| An order needs a saved preview, a newer message, and a clear yes in it | `app/agent/loop.py`, `app/agent/store.py` |
| What a clear yes is | `app/agent/yes.py` |
| A time that the model left out, or an "am" or "pm" the user never said | `app/agent/loop.py` |
| "Yes, now" is not a yes to a bill for later | `app/agent/loop.py` |
| Allergies said in the chat, such as "no peanuts" | `app/agent/allergies.py` |
| At most 8 model calls for one message | `app/agent/loop.py` |

### Use another model

Any OpenAI-compatible provider works. Set `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, `LLM_INPUT_PRICE` and `LLM_OUTPUT_PRICE` in `.env`. If it refuses `reasoning_effort`, set `LLM_REASONING_EFFORT=` to nothing.

### Rate limits

One order takes about 7 model calls of 2,000 to 2,500 tokens. A free Groq key may allow only 8,000 tokens a minute and 100 requests a day. When Genie reaches the limit for a minute, it waits as long as Groq asks, up to 60 seconds, so a reply can be slow. Check your limits at <https://console.groq.com/settings/limits>.

## Voice

| Endpoint | In | Out |
| --- | --- | --- |
| `POST /api/voice/transcribe` | a WAV file as the body: 16 kHz, one channel, 16 bits, 30 seconds at most | `{"text": "..."}`. Nothing is sent to Genie yet |
| `POST /api/voice/speak` | `{"message_id": 12}`: a message Genie wrote to this user. `reply_id` in the chat's `done` event is one | MP3, or `{"text", "language"}` for the browser's own voice, or 204 when there is nothing to say |
| `GET /api/voice/lines/{name}` | `order_placed` or `nothing_heard` | the same. The audio is made once and kept in `voice_lines` |

- The browser records webm or mp4, whichever it has, and turns that into WAV. So the server can measure the length and find silence by itself.
- Errors: `NOTHING_HEARD`, `BAD_RECORDING`, `RECORDING_TOO_LARGE`, `VOICE_LIMIT`, `VOICE_BUSY`, `VOICE_UNAVAILABLE`.
- Each request to a provider is a row in `voice_uses`, written before it is sent. The limits are counted from it, so they survive a restart. A failed request costs nothing and does not use up the day, but counts for the user's hour.
- `uv run python -m scripts.voice_usage` shows today. For the deployed app, run it with that `DATABASE_URL`.
- Sarvam is asked for Hindi in Latin letters (`translit`), because the checks for a yes and for allergies know those words best.
- Tests use fake providers, and never your credits.

## Group orders

All under `/api/groups`. The host is known by their login, and a friend by a cookie that is good for one group.

| Endpoint | Who | What |
| --- | --- | --- |
| `GET /restaurants`, `GET /mine`, `POST` | logged in | choose a restaurant, find your open group, make one. The answer to `POST` has the link's token, once |
| `POST /open`, `POST /join` | anyone with the token | look at the invitation, and join with `name`, `diet`, `allergens` (`["none"]` for none) |
| `GET /{id}`, `/{id}/menu`, `/{id}/events` | members | the group as this member may see it, once or live |
| `PUT /{id}/members/{member}/items/{dish}` | members | `{"quantity": 2, "note": "less spicy"}` for yourself. 0 removes it, and the host may do that for anyone |
| `DELETE /{id}/members/{member}` | members | leave. The host removes others |
| `POST /{id}/lock`, `/unlock`, `/preview`, `/order`, `/cancel`, `/link/cancel` | the host | as the names say. `/order` takes the `confirmation_id` from `/preview` |

- The website's link is `/group#TOKEN`. A browser does not send what is after `#`, so the token is in no log.
- `/events` sends the whole group as `group` after each change, and `gone` when this person is no longer in it.
- The rules are in `app/services/groups.py`. Group orders are not on the MCP server.

## The order simulator

While the app runs, it moves each order from PLACED to ACCEPTED, PREPARING, OUT_FOR_DELIVERY and DELIVERED, 20 seconds apart. Change that with `SIM_STEP_SECONDS`. After a restart it continues where it stopped.

It also releases scheduled orders at their `release_at`. It looks at the database once at startup, and then sleeps until the next step or release is due. With nothing to do it runs no queries at all, until a new order wakes it. `/health` asks the database only until it has answered once. So Neon can go to sleep.

The wake-up works inside one process, so run one worker.

## Scheduled orders

| Status | Next |
| --- | --- |
| `SCHEDULED` | `PLACED` at `release_at`, `SCHEDULE_FAILED` if a check fails then, or `CANCELLED` |
| `SCHEDULE_FAILED` | nothing. `reason` says why |

- `release_at` is `deliver_at` minus the delivery estimate. All times are saved in UTC. `deliver_at_ist` and `expected_at_ist` are written for people.
- `app/services/schedule.py` reads the time and has the rules. Errors: `SCHEDULE_UNCLEAR`, `SCHEDULE_PAST`, `SCHEDULE_TOO_SOON`, `SCHEDULE_TOO_FAR`, `SCHEDULE_CLOSED`, `CANNOT_RESCHEDULE`, and `DISH_UNAVAILABLE` for any order.
- The 60 minutes count when the bill is made. A yes within its 10 minutes is fine as long as `release_at` is still ahead.
- `POST /internal/release-due` needs `Authorization: Bearer RELEASE_SECRET`. Without the setting it answers 503.
- Tests move the clock with `tests/clock.py`.

## Tests

```sh
uv run pytest                  # everything
uv run pytest -m "not live"    # without the real AI model, as on GitHub
uv run pytest tests/test_browser.py   # only the website, in a real browser
uv run ruff check .
```

Tests use `TEST_DATABASE_URL` and create that database if it is missing. **They drop every table in it**, so they refuse to run unless its name ends in `_test`. Use the Docker database for tests even if the app uses Neon.

The website tests need Node, `npm install` in `frontend/`, and Google Chrome (or `uv run playwright install chromium`). They build the website when its files changed. `SCREENSHOTS=folder` also saves pictures.

Most chat tests use a scripted model. The 3 live tests use the real one and about 12 requests of your daily limit. They are skipped if there is no key or the limit is used up.

## Evals

There are two sets. The golden cases are the main one. The 40 intents came with the dataset.

### The golden cases

165 cases in `evals/golden/*.jsonl`. [REVIEW.md](evals/golden/REVIEW.md) has each in one line of simple English. The latest result is in [REPORT.md](evals/REPORT.md).

```sh
uv run python -m evals.run --level tool        # 93 cases, no AI model, free, also in CI
uv run python -m evals.run --smoke             # the 15 most important chats, with the real AI
uv run python -m evals.run --full              # all, the risky chats 3 times
uv run python -m evals.run --smoke --resume    # go on after the limit for the day
uv run python -m evals.compare OLD NEW         # what got better or worse, by label
```

| Option | Meaning |
| --- | --- |
| `--max-calls 90` | the most AI requests in this run. 90 if left out |
| `--ids N09,S07` | only these cases |
| `--label before` | a name for the result, so that a later run does not need its place |

- **The answers are not the app's.** `evals/golden/facts.py` works them out from the raw files in `dataset/` and imports nothing from `app`.
- **The database decides,** and the tool calls. "Order placed" without an order in the database is a fail. No AI judges anything.
- **Each case starts from nothing:** an empty database of its own (`genie_golden_...`, removed at the end) and a fake clock.
- **Not run** means that the rate limit or the provider stopped it. It is not a pass or a fail.
- **PERFORMING** needs a full run with every pass mark met. The exit code is 1 until the marks of the run are met.
- **Holdout** cases (30%) are for measuring only. Never change a prompt because of one.
- To add or change a case, edit `evals/golden/cases.py`, then `uv run python -m evals.golden.build` and `uv run python -m evals.golden.validate`.
- What you found out about a failure goes in `evals/golden/causes.json`, and the report shows it.

### The 40 intents

These measure the real agent on the 40 requests in `data/intents.json`. Nothing is simulated except the user: a real HTTP request, the real AI model, the real MCP server and a real Postgres database.

```sh
uv run python -m evals.mcp_traps                       # 15 traps, no AI model, free
uv run python -m evals.run --label baseline            # all 40, saved after each one
uv run python -m evals.run --label baseline --resume   # go on after a limit stopped it
uv run python -m evals.run --label try --ids 1,5,9 --delay 10
```

The report is printed, and saved as `evals/results/<label>.json` and `.md`. The evals use a database of their own, `genie_evals`, next to your test database. The environment variable `EVAL_DATABASE_URL` overrides it. They refuse to use your main one.

- **The checker is separate.** `evals/check.py` reads `data/*.json` and imports nothing from `app`, so a bug in the guardrails cannot hide itself. `tests/test_evals.py` gives it wrong results on purpose, and it must fail them.
- **Every intent** is also checked for diet, allergens and orders without a yes, whatever it expects.
- **Follow-ups are fixed:** "yes" to a bill, "yes, the first one" to an alternative, 4 messages at most.
- **Not finished** means that the model could not be reached. It is not a pass or a fail, and `--resume` runs it again. An error in the app itself is a fail.
- **One label measures one version.** If anything in `app/` or `data/`, or the model, changes, `--resume` refuses. Finish a run before you change the code, or run it from a copy.

The results, and their limits, are in [the main README](../README.md#eval-results).

## Changing a table

Edit `app/models.py`, then:

```sh
uv run alembic revision --autogenerate --rev-id 0010 -m "what changed"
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
| `/api/chat` answers 503 | `.env` has no `LLM_API_KEY` or `GROQ_API_KEY` |
| `Voice is not available right now` | No `SARVAM_API_KEY` or `GROQ_API_KEY`, or both providers failed. The log has the status |
| `This browser cannot record here` | The page is not on HTTPS or `localhost`, or the browser is old |
| `/` or `/chat` answers 503 | The website is not built: `npm run build` in `frontend/` |
| `This request did not come from our website` | `PUBLIC_URL` is not the address in the browser |
| Logged out again at once, in Safari | `COOKIE_SECURE=false` is missing for `http://localhost` |
| `/mcp` answers 401 | The token is missing, wrong, expired or revoked |
| `/api/eval/token` answers 429 | More than `EVAL_TOKENS_PER_HOUR` from one IP address |
| `/mcp` answers 421 | `PUBLIC_HOST` is not the host name in the URL |
| `/mcp` answers 403 | A web page called it from a site that is not `PUBLIC_URL` |
| `Seed failed: dishes.json row ... is not valid` | That row in the data file is wrong. Nothing was saved |
