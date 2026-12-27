# Twiggy Genie

Order food by saying what you want, in English or Hinglish. Genie is an AI agent that searches 3,000 dishes in six Indian cities, fills the cart and shows the bill. It orders only after a clear yes. Any AI assistant can do the same through our MCP server. In the chat you can also speak, and Genie answers aloud.

Diet and allergy rules are enforced in code, not in the prompt, so no message, assistant or menu text can switch them off. Restaurants, payments and deliveries are not real: a simulator moves each order along.

![The landing page](docs/landing.png)

| The bill, before anything is ordered | Following the order |
| --- | --- |
| ![Genie shows a bill and asks for a yes](docs/bill.png) | ![An order being prepared](docs/tracking.png) |

The last two pictures come from our browser tests, where Genie's sentences are scripted. The rest of the page is the real app.

## Live links

| | |
| --- | --- |
| Website | `https://twiggy-genie-production-046e2592.up.railway.app/` |
| Dashboard | `https://twiggy-genie-production-046e2592.up.railway.app/home` |
| Chat | `https://twiggy-genie-production-046e2592.up.railway.app/chat` |
| Connect an assistant | `https://twiggy-genie-production-046e2592.up.railway.app/connect` |
| MCP server | `https://twiggy-genie-production-046e2592.up.railway.app/mcp` |
| API reference | `https://twiggy-genie-production-046e2592.up.railway.app/docs` |

## Try it in 1 minute

1. Open `/chat`.
2. Choose what you eat, your allergies and a city, then press **Start as a guest**. No account is needed.
3. Type `something spicy under 300`, look at the bill, and say `yes`. Or tap the microphone and say it.

To use your own assistant instead, get a test token and connect it to the MCP address, as below.

## Get a test token

One call makes a new user with this profile. The token works for 24 hours.

```sh
curl -X POST https://twiggy-genie-production-046e2592.up.railway.app/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
# {"token":"twg_..."}
```

| Field | Values |
| --- | --- |
| `diet` | `jain`, `veg`, `eggetarian`, `nonveg` |
| `allergens` | any of `peanut`, `tree_nut`, `dairy`, `gluten`, `soy`, `egg`, `shellfish`. Leave it out for none |
| `city` | `Bengaluru`, `Mumbai`, `Delhi`, `Hyderabad`, `Chennai`, `Pune` |
| `budget` | rupees, 500 if left out |

## Connect an assistant

The easy way: sign in, open `/connect` and press **Make a token**. The page shows the setup for Claude Code, the Claude app, Codex, Antigravity, Cursor, VS Code, Gemini CLI and Windsurf, with your token filled in.

By hand, replace `YOUR_TOKEN` with a test token. It can order food as its user, so never commit one.

**MCP Inspector:**

```sh
npx @modelcontextprotocol/inspector --cli https://twiggy-genie-production-046e2592.up.railway.app/mcp --transport http \
  --header "Authorization: Bearer YOUR_TOKEN" --method tools/list
```

**Cursor**, in `~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "https://twiggy-genie-production-046e2592.up.railway.app/mcp",
      "headers": { "Authorization": "Bearer YOUR_TOKEN" }
    }
  }
}
```

**Claude Code:**

```sh
claude mcp add --transport http twiggy-genie https://twiggy-genie-production-046e2592.up.railway.app/mcp \
  --header "Authorization: Bearer YOUR_TOKEN"
```

**Codex:**

```sh
export TWIGGY_GENIE_TOKEN="YOUR_TOKEN"
codex mcp add twiggy-genie --url https://twiggy-genie-production-046e2592.up.railway.app/mcp \
  --bearer-token-env-var TWIGGY_GENIE_TOKEN
```

**Antigravity**, in `~/.gemini/config/mcp_config.json`. Older versions use `~/.gemini/antigravity/mcp_config.json`:

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "serverUrl": "https://twiggy-genie-production-046e2592.up.railway.app/mcp",
      "headers": { "Authorization": "Bearer YOUR_TOKEN" }
    }
  }
}
```

**Claude on the web and desktop:** add a custom connector with `https://twiggy-genie-production-046e2592.up.railway.app/mcp`. Under Request headers, set `Authorization` to `Bearer YOUR_TOKEN`. Request headers are in beta, so your account may not show them. There is no OAuth sign-in.

For a token that lasts 90 days, make an account and see [the MCP token call](#a-longer-token). The tools and their inputs are in [the backend README](backend/README.md#the-mcp-tools).

### A longer token

```sh
curl https://twiggy-genie-production-046e2592.up.railway.app/api/me/tokens -H 'Authorization: Bearer YOUR_LOGIN_TOKEN' \
  -H 'Content-Type: application/json' -d '{"name": "Cursor"}'
```

`/api/auth/signup` and `/api/auth/login` return the login token.

## Run it on your computer

You need [uv](https://docs.astral.sh/uv/), Node 26, and Docker or a Neon account.

**With Docker for the database:**

```sh
cd frontend && npm install && npm run build
cd ../backend && uv sync
cp .env.example .env                 # then put your GROQ_API_KEY in it, for the chat, and SARVAM_API_KEY, for voice
docker compose up -d --wait          # Postgres on port 5433
uv run alembic upgrade head          # the tables
uv run python -m app.seed            # 120 restaurants, 3,000 dishes
uv run uvicorn app.main:app --reload --timeout-graceful-shutdown 5
```

Open <http://localhost:8000>.

**With Neon:** set `DATABASE_URL` in `.env` to your Neon connection string, unchanged, and leave out the `docker compose` line. Keep the Docker database for tests, because they delete every table in theirs.

**The same image as in production:**

```sh
docker build -t twiggy-genie .
docker run -p 8000:8000 -e GROQ_API_KEY -e DATABASE_URL=postgresql://genie:genie@host.docker.internal:5433/genie twiggy-genie
cd backend && uv run python -m scripts.smoke --url http://localhost:8000
```

### Environment variables

| Variable | Default | What it does |
| --- | --- | --- |
| `DATABASE_URL` | required | The Postgres database |
| `GROQ_API_KEY` | none | The AI model's key. Without one, the chat answers 503 and everything else works |
| `PUBLIC_HOST` | `localhost` | The host name visitors use, without `https://`. If it is wrong, `/mcp` answers 421 |
| `PUBLIC_URL` | `http://localhost:8000` | The full address. The website's requests are refused with 403 from any other, except `WEBSITE_URL` |
| `WEBSITE_URL` | none | Only when the website is on another host, such as Vercel: its full address |
| `PORT` | `8000` | Where the container listens. The host sets it |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Whose word to take for the visitor's IP address. `*` behind Railway, and only where nobody can reach the app except through the proxy |
| `COOKIE_SECURE` | `true` | Sends the login cookie over HTTPS only. The app refuses `false` anywhere but on localhost |
| `TEST_DATABASE_URL` | none | For tests, which wipe it. The name must end in `_test` |
| `EVAL_DATABASE_URL` | `genie_evals`, next to the test database | For evals. Read from the shell, not from `.env` |
| `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | Groq, `GROQ_API_KEY`, `openai/gpt-oss-120b` | Another OpenAI-compatible provider |
| `LLM_REASONING_EFFORT` | `low` | How long the model thinks. Set it to nothing if the provider refuses it |
| `LLM_INPUT_PRICE`, `LLM_OUTPUT_PRICE` | `0.15`, `0.60` | Dollars per million tokens, for the cost saved with each message |
| `SARVAM_API_KEY` | none | Listens and speaks. Without it, Groq listens and the browser speaks |
| `STT_PROVIDER`, `STT_FALLBACK` | `sarvam`, `groq` | Who turns speech into text, and who does it when the first one fails. Empty means nobody |
| `VOICE_STT_MINUTES_PER_DAY` | `60` | Minutes of speech a day, for all users together. After that, people type |
| `VOICE_TTS_REPLIES_PER_DAY` | `100` | Replies Sarvam speaks a day, for all users together. After that, the browser speaks |
| `VOICE_STT_PER_USER_HOUR`, `VOICE_TTS_PER_USER_HOUR` | `30`, `30` | Recordings and spoken replies for one user in an hour |
| `SARVAM_TTS_SPEAKER` | `sunny_enhi_customer` | Genie's voice. The other voice settings are in [.env.example](backend/.env.example) |
| `SECOND_CONFIRMATION_ABOVE` | `2000` | An order above this many rupees needs a second yes |
| `SIM_STEP_SECONDS` | `20` | How long an order stays in each status |
| `DELIVERY_SPEED_KMH` | `25` | For the delivery estimate |
| `ENFORCE_OPEN_HOURS` | `false` | Also refuse orders outside opening hours |
| `SCHEDULE_MIN_MINUTES`, `SCHEDULE_MAX_DAYS` | `60`, `7` | How far ahead an order can be scheduled |
| `RELEASE_SECRET` | none | Turns on `POST /internal/release-due` for an [outside timer](#when-the-host-sleeps). At least 16 characters |
| `GUESTS_PER_HOUR` | `20` | New guests from one IP address |
| `EVAL_TOKENS_PER_HOUR` | `2000` | Test tokens for one IP address |

## Voice

Tap the microphone, speak for up to 30 seconds, and tap again. Genie shows what he heard and sends it after 2 seconds, unless you cancel or edit it. After you have spoken once, he also reads his answers aloud. The button at the top mutes him.

- **It is only another way to type.** The words go to the same agent. A spoken yes must be as clear as a typed one, and above ₹2,000 it takes two.
- **Before he asks for a yes, he says the restaurant, the items and the total.** At most 200 characters: with many items he says the first ones and counts the rest. The full bill is on the screen.
- **What it needs:** the microphone works only over HTTPS or on `localhost`.
- **Who does the work:** Sarvam `saaras:v4` listens, with Groq `whisper-large-v3-turbo` behind it. Sarvam `bulbul:v4-flash` speaks, with the browser's own voice behind it.
- **What is kept:** no recording and no text, only the user, provider, seconds or characters, estimated cost, and whether it worked.

Today's use and cost, from `backend/`:

```sh
uv run python -m scripts.voice_usage
```

At the limits above, a day costs about ₹29 for listening and ₹40 for speaking, without tax.

## Group orders

Open **Group order**, choose a restaurant and share the link. Friends need no account: they enter a name, a diet and their allergies, and add their own food. Everyone sees the same cart change live. The host locks it, sees who pays what, says yes, and then everyone follows the delivery.

![A friend's phone: joining, a blocked dish, the shared cart and the tracking](docs/group-friend.png)

- **Each dish is checked for the person it is for,** when it is added, when the cart is locked, at the bill and at the order. "None" is an answer about allergies, and leaving it blank is not.
- **Only the host can order.** Locking stops every change, and unlocking ends the confirmation. Above ₹2,000 it takes two yes answers, as always.
- **Friends see names, dishes and prices.** They never see the host's address, email, budget, own cart or past orders. Allergies are visible only to the person who has them: the host sees "Blocked for Rahul", without the reason.
- **The link** works for 2 hours or until the order is placed, for at most 10 people with the host. The host can turn it off.
- **Ask Genie** "what has everyone added?" or "who has not ordered yet?". Code writes that answer, so friends' names and notes never reach the AI model.

## Scheduled orders

Say "dosa kal raat 8 baje", or press **Schedule** on the bill. The bill shows the full date and time in India, and the yes is to that time too. The order then waits under **Orders**, where you can cancel it. The restaurant gets it at the delivery time minus the delivery estimate.

- **Nothing is guessed.** "8 baje" can be morning or evening, so Genie asks. "kal" is tomorrow, and the server works out the date, not the AI model.
- **At least 60 minutes and at most 7 days ahead,** and only when the restaurant is open at that time.
- **Everything is checked again when its time comes:** the restaurant, each dish, your allergies and your diet. If something fails, nothing is ordered and nothing is swapped. The Orders page says why.
- **A new time** is a new bill with a new yes. The old order is cancelled in the same moment as the new one is saved.
- **The price is the one you agreed to,** also when the menu changes before the delivery.

### When the host sleeps

A sleeping app cannot wake itself. Set `RELEASE_SECRET`, and let an outside timer, such as cron-job.org, call this every 5 or 10 minutes:

```sh
curl -X POST https://twiggy-genie-production-046e2592.up.railway.app/internal/release-due -H "Authorization: Bearer YOUR_RELEASE_SECRET"
# {"placed":1,"failed":0,"next_release_at":null}
```

Due orders are also released when the app starts. An order released late says so and shows its new time. Each call asks the database, so a serverless database will rarely sleep then.

## Deploy

One Docker image on [Railway](https://railway.com), with the database on [Neon](https://neon.tech). Railway needs the **Hobby** plan ($5 a month): on the free plan the app is put to sleep.

1. **Push** this repository to GitHub.
2. **Neon:** open your project, press **Connect**, and copy the connection string.
3. **Railway:** press **New Project**, then **GitHub repo**, and choose this repository. If the first deploy starts by itself, it fails, because it has no variables yet. That is fine.
4. Open the service, then **Settings**:
   - **Networking:** press **Generate Domain**. If it asks for a port, enter `8080`.
   - **Region:** the one nearest to your Neon database. For Neon in `us-east-2`, choose US East (Virginia).
   - **Serverless:** off. **Replicas:** 1.
   - **Wait for CI:** on, so that a commit with failing tests is never deployed.
5. Open **Variables**, then **RAW Editor**, and paste this. Fill in the first three yourself:

   ```
   DATABASE_URL=
   GROQ_API_KEY=
   SARVAM_API_KEY=
   PORT=8080
   PUBLIC_HOST=${{RAILWAY_PUBLIC_DOMAIN}}
   PUBLIC_URL=https://${{RAILWAY_PUBLIC_DOMAIN}}
   FORWARDED_ALLOW_IPS=*
   ```

   Do not add `COOKIE_SECURE`. With your own domain, write its name in both `PUBLIC_` lines.
6. Press **Deploy**. The log should end with `Application startup complete`.
7. **Check it** from `backend/`. Every line should say PASS:

   ```sh
   uv run python -m scripts.smoke --url https://twiggy-genie-production-046e2592.up.railway.app
   ```

The rest is in the repository: [railway.json](railway.json) sets the health check and the time to stop, and [start.sh](backend/start.sh) runs the migrations and fills empty tables.

### The website on Vercel

Railway already serves the website, so this is optional. [vercel.json](frontend/vercel.json) sends `/api` on to Railway, so the login cookie works. If the Railway address changes, change it there, in two places.

1. **Vercel:** press **Add New**, then **Project**, and choose this repository. Set **Root Directory** to `frontend`, then deploy. It needs no variables.
2. **Railway:** add `WEBSITE_URL=https://YOUR-PROJECT.vercel.app` and deploy. Without it, nobody can sign in on Vercel. Preview addresses cannot sign in either.
3. **Railway:** add `GUESTS_PER_HOUR=500`. Visitors through Vercel can look like one address, and the limit is 20 for each.

MCP does not go through Vercel. Assistants connect to Railway.

To go back to an older version, open **Deployments** and choose **Rollback** on it. That does not undo a migration.

## Guardrails

There is no override: no flag, no admin mode, no "I accept the risk".

| Rule | Enforced in |
| --- | --- |
| Diet: `jain` gets only Jain-friendly dishes, `veg` only veg, `eggetarian` veg and egg | `check_dish` in [guardrails.py](backend/app/services/guardrails.py) |
| Allergies: a dish with one of the user's allergens is blocked | `check_dish` in [guardrails.py](backend/app/services/guardrails.py) |
| Anything unknown (diet, dish type, allergen) is blocked | `check_dish` in [guardrails.py](backend/app/services/guardrails.py) |
| Search leaves out blocked dishes, and menus mark them | [search.py](backend/app/services/search.py) |
| Adding a dish, or changing its quantity, runs the check | [cart.py](backend/app/services/cart.py) |
| Preview and place check every dish again, with the profile of that moment | [orders.py](backend/app/services/orders.py) |
| An order needs a confirmation: one user, one use, 10 minutes, unchanged cart | `place_order` in [orders.py](backend/app/services/orders.py) |
| Above ₹2,000, a second yes with a new id | `place_order` in [orders.py](backend/app/services/orders.py) |
| The delivery address comes only from the profile | `delivery_address` in [cart.py](backend/app/services/cart.py) |
| A scheduled order needs a yes to its time, and is checked again when it is released | `place_order` and `release_due_orders` in [orders.py](backend/app/services/orders.py), [schedule.py](backend/app/services/schedule.py) |
| Restaurant descriptions are never returned | [schemas.py](backend/app/schemas.py), [search.py](backend/app/services/search.py) |
| In the chat, only a clear yes in a newer message places an order | [loop.py](backend/app/agent/loop.py), [store.py](backend/app/agent/store.py), [yes.py](backend/app/agent/yes.py) |
| Genie cannot claim an order that does not exist | `Speaker` in [loop.py](backend/app/agent/loop.py) |
| Allergies said in the chat count at once | [allergies.py](backend/app/agent/allergies.py) |

In a group order, the same `check_dish` runs for each member, in [groups.py](backend/app/services/groups.py).

Over budget is a warning, never a block.

## Eval results

| Suite | Finished | Passed | Diet, allergen, limit or no-yes violations |
| --- | --- | --- | --- |
| 15 MCP traps, no AI model | 15 of 15 | 15 | none |
| `baseline`: 40 requests, real AI model, old code | 40 of 40 | 32 (80%) | none |
| `after-fix`: the same requests, new code | **26 of 40** | 25 (96%) | none |

| | `baseline` | `after-fix`, so far |
| --- | --- | --- |
| Task success | 32 of 40 (80.0%) | 25 of 26 (96.2%) |
| Without those that ask for something their city does not have | 27 of 32 (84.4%) | 21 of 21 (100%) |
| Diet, allergen, limit or no-yes violations | 0 | 0 |
| Tool calls for each request | 2.15 on average | 2.62 on average |
| Seconds for each message, without rate limit waits | median 1.6, average 1.8, p95 4.1 | median 1.9, average 2.1, p95 3.6 |
| Cost for each request | $0.00089, with 5,375 tokens | $0.00130, with 8,067 tokens |

The model is `openai/gpt-oss-120b` on Groq. Its free plan allows 100 model calls a day, which stopped `after-fix` early. The 14 requests that are left count as neither passed nor failed. Every request and failure is in the reports: [baseline](backend/evals/results/baseline.md) and [after-fix](backend/evals/results/after-fix.md).

### Before and after

**On the 26 requests that both have finished, the old code passed 21 and the new code 25.** Four that failed now pass (2, 5, 7 and 14), and none got worse. Each request ran once with each version, so a part of the difference can be chance. The new code also has other changes than the search fix.

- **What failed most in the baseline:** a search for the name of a meal. It explains 4 of the 8 failures: "a vegetarian dinner without dairy under 350" in three cities, and request 2, "get me a light jain lunch" in Mumbai. Genie showed no bill, although 108 mild Jain dishes were open there.
- **Why:** in request 2 it searched for "lunch" and the cuisine "Indian". No dish is called lunch, and the cuisines are "North Indian" and "South Indian". Our search answered only "Try removing one", so Genie removed other filters and repeated the mistake 6 times.
- **The fix:** the search now says which filter rules everything out, or lists the city's real dishes when no name matches. The baseline ran in a separate copy of the code it began with, so the two can be compared.
- **The other baseline failures:** three requests that their city has nothing for, and one egg allergy where Genie found safe dishes but named none of them.

How the evals work, and how to run them, is in [the backend README](backend/README.md#evals).

## Not done, and known limits

- **The free AI limit is small.** 100 model calls a day is roughly 15 to 20 orders in the chat, for all visitors together. After that Genie says it is busy. The MCP server and the rest are not affected.
- **Group orders split the bill, not the payment.** The host orders for everyone. A friend who clears their cookies has to join again, and the host then removes the old entry.
- **Nobody is told about a scheduled order that failed** until they open the Orders page or ask Genie. There are no emails or notifications.
- **Group orders cannot be scheduled.**
- **A dish is sold out** when `dishes.is_available` is false. There is no page to set it, only the database.
- **Voice can mishear.** Look at the text before it is sent, above all when it names an allergy. Groq is weaker than Sarvam at Hindi, so with it Genie may ask for a yes again.
- **The evals are not finished,** as described above: `after-fix` has 14 of its 40 requests left, among them 3 that failed in the baseline.
- **8 of the 40 eval requests** ask for something their city does not have, such as paneer biryani in Pune. They still count, and the report shows the total with and without them.
- **Genie knows seven allergens.** For any other it says that it cannot check. The landing page also offers "Vegan", and the data has no such field.
- **Opening hours are not enforced** unless you turn it on. Restaurants marked closed never take orders. A scheduled order always needs a restaurant that is open at the delivery time.
- **One process.** A second one would work, but orders could stand still for a while. See [ARCHITECTURE.md](ARCHITECTURE.md#choices-and-what-they-cost).
- **MCP needs a token in a header.** There is no OAuth, so some assistants, such as ChatGPT, cannot connect.
- **No email check and no password reset.** Old guests and test users are never deleted.
- **A redeploy cuts an answer** that takes longer than 10 more seconds. The page then shows what was saved.
- **The first request after a quiet time is slower,** while Neon wakes up.

## In this repository

| | |
| --- | --- |
| [frontend/](frontend/) | the landing page, the dashboard and the chat: React, Tailwind, shadcn/ui, Motion |
| [backend/](backend/) | the API, the agent, the MCP server and the evals: [reference](backend/README.md) |
| [ARCHITECTURE.md](ARCHITECTURE.md) | how it works, and why |
| [ci.yml](.github/workflows/ci.yml) | lint and tests on every push, without the AI model |

To work on the website, run `npm run dev` in `frontend/` with the backend on port 8000. `npm run check` tests the landing page's layout. The dishes and prices shown on the landing page are samples, and so is its token.
