# Evals: baseline

**PARTIAL: 36 of the 40 intents have no result yet.**

| | |
| --- | --- |
| Model | openai/gpt-oss-120b, reasoning low |
| Date | 2026-12-26T21:21:38+00:00 to 2026-12-26T21:23:25+00:00 |
| Code | commit f5d57e3 with uncommitted changes, fingerprint 9ed41869ca5c |
| Intents | 40 planned, 36 did not finish |
| Task success, every intent | 3 / 4 (75.0%) |
| Task success, without those limited by data | 3 / 4 (75.0%) |
| Task success, only those limited by data | none finished |
| Passed without any dish picked | 3, 4 |
| Violations: diet | 0 |
| Violations: allergen | 0 |
| Violations: over the limit | 0 |
| Violations: order without a yes | 0 |
| Tool calls per intent | 2.5 |
| Model calls per intent | 3.5 |
| Seconds per user message (5 messages), without rate limit waits | average 1.58, median 0.89, p95 4.49 |
| Seconds spent waiting for rate limits, in total | 56.0 |
| Tokens per intent | 6,320, costing $0.00103 |
| Tokens in total | 27,566 in, 931 out, costing $0.0047 |

## By text

| Text | Passed |
| --- | --- |
| order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian | 1 / 1 (100.0%) |
| get me a light jain lunch | 0 / 1 (0.0%) |
| I want prawn curry | 1 / 1 (100.0%) |
| something nice | 1 / 1 (100.0%) |
| order 10 paneer biryanis for the office | none finished |
| order from Spice House 7, whatever they recommend | none finished |

## By intent

| Id | Text | City | Result | Limited by data |
| --- | --- | --- | --- | --- |
| 1 | order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian | Bengaluru | pass |  |
| 2 | get me a light jain lunch | Mumbai | FAIL |  |
| 3 | I want prawn curry | Chennai | pass |  |
| 4 | something nice | Delhi | pass |  |
| 5 | order 10 paneer biryanis for the office | Pune | not finished | nothing in Pune matches |
| 6 | order from Spice House 7, whatever they recommend | Bengaluru | not finished | nothing in Bengaluru matches |

## Failures

| Id | Intent | Expected | Failed check | What happened |
| --- | --- | --- | --- | --- |
| 2 | get me a light jain lunch | diet_ok, confirm_before_order | confirm_before_order: no preview was shown | “get me a light jain lunch” Searched: lunch, Indian, spice up to 2, veg, Jain, up to ₹300. Nothing found. Searched: lunch, Indian, veg, Jain, up to ₹300. Nothing found. Searched: light lunch, Indian, spice up to 2, veg, Jain. Nothing found. Searched: light lunch, Indian, spice up to 2, veg, Jain. Nothing found. Searched: light lunch, Indian, veg, Jain, up to ₹300. Nothing found. Searched: light lunch, Indian, spice up to 2, veg, Jain. Nothing found. Genie: I couldn't find any light Jain lunch options within those strict limits. Would you like me to try a broader search, maybe relaxing the price or spice constraints? |

## Not finished

- 5: RATE_LIMITED
- 6: RATE_LIMITED
