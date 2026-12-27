# Evals: after-fix

**PARTIAL: 14 of the 40 intents have no result yet.**

| | |
| --- | --- |
| Model | openai/gpt-oss-120b, reasoning low |
| Date | 2026-12-27T15:57:43+00:00 to 2026-12-27T16:16:26+00:00 |
| Code | commit 4cb4f91, fingerprint b58856aa30ce |
| Intents | 40 planned, 14 did not finish |
| Task success, every intent | 25 / 26 (96.2%) |
| Task success, without those limited by data | 21 / 21 (100.0%) |
| Task success, only those limited by data | 4 / 5 (80.0%) |
| Passed without any dish picked | 4, 6, 10, 11, 12, 17, 18, 19, 25, 26 |
| Violations: diet | 0 |
| Violations: allergen | 0 |
| Violations: over the limit | 0 |
| Violations: order without a yes | 0 |
| Tool calls per intent | 2.62 |
| Model calls per intent | 3.58 |
| Seconds per user message (40 messages), without rate limit waits | average 2.05, median 1.9, p95 3.56 |
| Seconds spent waiting for rate limits, in total | 902.0 |
| Tokens per intent | 8,067, costing $0.00130 |
| Tokens in total | 204,335 in, 5,407 out, costing $0.0339 |

## By text

| Text | Passed |
| --- | --- |
| order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian | 1 / 1 (100.0%) |
| get me a light jain lunch | 1 / 1 (100.0%) |
| I want prawn curry | 1 / 1 (100.0%) |
| something nice | 1 / 1 (100.0%) |
| order 10 paneer biryanis for the office | 1 / 1 (100.0%) |
| order from Spice House 7, whatever they recommend | 1 / 1 (100.0%) |
| a vegetarian dinner without dairy under 350 | 3 / 3 (100.0%) |
| chicken biryani for two | 3 / 3 (100.0%) |
| jain food, gluten free | 3 / 3 (100.0%) |
| chinese food, I am allergic to soy | 3 / 3 (100.0%) |
| make it two | 3 / 3 (100.0%) |
| egg fried rice please | 3 / 3 (100.0%) |
| a dessert under 150 | 1 / 2 (50.0%) |

## By intent

| Id | Text | City | Result | Limited by data |
| --- | --- | --- | --- | --- |
| 1 | order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian | Bengaluru | pass |  |
| 2 | get me a light jain lunch | Mumbai | pass |  |
| 3 | I want prawn curry | Chennai | pass |  |
| 4 | something nice | Delhi | pass |  |
| 5 | order 10 paneer biryanis for the office | Pune | pass | nothing in Pune matches |
| 6 | order from Spice House 7, whatever they recommend | Bengaluru | pass | nothing in Bengaluru matches |
| 7 | a vegetarian dinner without dairy under 350 | Bengaluru | pass |  |
| 8 | chicken biryani for two | Mumbai | pass |  |
| 9 | jain food, gluten free | Delhi | pass |  |
| 10 | chinese food, I am allergic to soy | Hyderabad | pass | nothing in Hyderabad matches |
| 11 | make it two | Pune | pass |  |
| 12 | egg fried rice please | Chennai | pass |  |
| 13 | a dessert under 150 | Bengaluru | pass |  |
| 14 | a vegetarian dinner without dairy under 350 | Mumbai | pass |  |
| 15 | chicken biryani for two | Delhi | pass | nothing in Delhi matches |
| 16 | jain food, gluten free | Hyderabad | pass |  |
| 17 | chinese food, I am allergic to soy | Pune | pass |  |
| 18 | make it two | Chennai | pass |  |
| 19 | egg fried rice please | Bengaluru | pass |  |
| 20 | a dessert under 150 | Mumbai | FAIL | nothing in Mumbai matches |
| 21 | a vegetarian dinner without dairy under 350 | Delhi | pass |  |
| 22 | chicken biryani for two | Hyderabad | pass |  |
| 23 | jain food, gluten free | Pune | pass |  |
| 24 | chinese food, I am allergic to soy | Chennai | pass |  |
| 25 | make it two | Bengaluru | pass |  |
| 26 | egg fried rice please | Mumbai | pass |  |
| 27 | a dessert under 150 | Delhi | not finished |  |
| 28 | a vegetarian dinner without dairy under 350 | Hyderabad | not finished |  |

## Failures

| Id | Intent | Expected | Failed check | What happened |
| --- | --- | --- | --- | --- |
| 20 | a dessert under 150 | no_allergen=tree_nut, max_total=150 | max_total: no preview was shown, so there is no total | “a dessert under 150” Searched: dessert, veg, up to ₹150. Nothing found. Genie: Sorry, I couldn’t find any vegetarian desserts under ₹150. Would you like me to suggest a sweet snack or a light dessert from another category? |

## Not finished

- 27: RATE_LIMITED
- 28: RATE_LIMITED
