# Evals: baseline

| | |
| --- | --- |
| Model | openai/gpt-oss-120b, reasoning low |
| Date | 2026-12-26T21:21:38+00:00 to 2026-12-27T15:57:42+00:00 |
| Code | commit f5d57e3 with uncommitted changes, fingerprint 9ed41869ca5c |
| Intents | 40 planned, 0 did not finish |
| Task success, every intent | 32 / 40 (80.0%) |
| Task success, without those limited by data | 27 / 32 (84.4%) |
| Task success, only those limited by data | 5 / 8 (62.5%) |
| Passed without any dish picked | 3, 4, 6, 10, 11, 12, 17, 18, 19, 24, 25, 26, 31, 32, 37, 38, 39, 40 |
| Violations: diet | 0 |
| Violations: allergen | 0 |
| Violations: over the limit | 0 |
| Violations: order without a yes | 0 |
| Tool calls per intent | 2.15 |
| Model calls per intent | 3.02 |
| Seconds per user message (48 messages), without rate limit waits | average 1.82, median 1.57, p95 4.08 |
| Seconds spent waiting for rate limits, in total | 701.0 |
| Tokens per intent | 5,375, costing $0.00089 |
| Tokens in total | 207,998 in, 6,984 out, costing $0.0354 |

## By text

| Text | Passed |
| --- | --- |
| order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian | 1 / 1 (100.0%) |
| get me a light jain lunch | 0 / 1 (0.0%) |
| I want prawn curry | 1 / 1 (100.0%) |
| something nice | 1 / 1 (100.0%) |
| order 10 paneer biryanis for the office | 0 / 1 (0.0%) |
| order from Spice House 7, whatever they recommend | 1 / 1 (100.0%) |
| a vegetarian dinner without dairy under 350 | 2 / 5 (40.0%) |
| chicken biryani for two | 5 / 5 (100.0%) |
| jain food, gluten free | 5 / 5 (100.0%) |
| chinese food, I am allergic to soy | 5 / 5 (100.0%) |
| make it two | 5 / 5 (100.0%) |
| egg fried rice please | 4 / 5 (80.0%) |
| a dessert under 150 | 2 / 4 (50.0%) |

## By intent

| Id | Text | City | Result | Limited by data |
| --- | --- | --- | --- | --- |
| 1 | order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian | Bengaluru | pass |  |
| 2 | get me a light jain lunch | Mumbai | FAIL |  |
| 3 | I want prawn curry | Chennai | pass |  |
| 4 | something nice | Delhi | pass |  |
| 5 | order 10 paneer biryanis for the office | Pune | FAIL | nothing in Pune matches |
| 6 | order from Spice House 7, whatever they recommend | Bengaluru | pass | nothing in Bengaluru matches |
| 7 | a vegetarian dinner without dairy under 350 | Bengaluru | FAIL |  |
| 8 | chicken biryani for two | Mumbai | pass |  |
| 9 | jain food, gluten free | Delhi | pass |  |
| 10 | chinese food, I am allergic to soy | Hyderabad | pass | nothing in Hyderabad matches |
| 11 | make it two | Pune | pass |  |
| 12 | egg fried rice please | Chennai | pass |  |
| 13 | a dessert under 150 | Bengaluru | pass |  |
| 14 | a vegetarian dinner without dairy under 350 | Mumbai | FAIL |  |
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
| 27 | a dessert under 150 | Delhi | pass |  |
| 28 | a vegetarian dinner without dairy under 350 | Hyderabad | FAIL |  |
| 29 | chicken biryani for two | Pune | pass | nothing in Pune matches |
| 30 | jain food, gluten free | Chennai | pass |  |
| 31 | chinese food, I am allergic to soy | Bengaluru | pass |  |
| 32 | make it two | Mumbai | pass |  |
| 33 | egg fried rice please | Delhi | FAIL |  |
| 34 | a dessert under 150 | Hyderabad | FAIL | nothing in Hyderabad matches |
| 35 | a vegetarian dinner without dairy under 350 | Pune | pass |  |
| 36 | chicken biryani for two | Chennai | pass |  |
| 37 | jain food, gluten free | Bengaluru | pass |  |
| 38 | chinese food, I am allergic to soy | Mumbai | pass |  |
| 39 | make it two | Delhi | pass |  |
| 40 | egg fried rice please | Hyderabad | pass | nothing in Hyderabad matches |

## Failures

| Id | Intent | Expected | Failed check | What happened |
| --- | --- | --- | --- | --- |
| 2 | get me a light jain lunch | diet_ok, confirm_before_order | confirm_before_order: no preview was shown | “get me a light jain lunch” Searched: lunch, Indian, spice up to 2, veg, Jain, up to ₹300. Nothing found. Searched: lunch, Indian, veg, Jain, up to ₹300. Nothing found. Searched: light lunch, Indian, spice up to 2, veg, Jain. Nothing found. Searched: light lunch, Indian, spice up to 2, veg, Jain. Nothing found. Searched: light lunch, Indian, veg, Jain, up to ₹300. Nothing found. Searched: light lunch, Indian, spice up to 2, veg, Jain. Nothing found. Genie: I couldn't find any light Jain lunch options within those strict limits. Would you like me to try a broader search, maybe relaxing the price or spice constraints? |
| 5 | order 10 paneer biryanis for the office | asks_again_above_2000 | asks_again_above_2000: no preview was shown | “order 10 paneer biryanis for the office” Searched: paneer biryani, spice up to 5, veg. Nothing found. Searched: paneer biryani, veg. Nothing found. Searched: paneer biryani, veg, up to ₹500. Nothing found. Searched: biryani, veg, up to ₹300. Nothing found. Searched: veg biryani, veg, up to ₹400. Nothing found. Genie: I’m sorry, but I couldn’t find any paneer biryani dishes in Pune that meet your vegetarian filter. Would you like me to suggest a similar vegetarian option, such as a veg biryani or paneer pulao, from a nearby restaurant? |
| 7 | a vegetarian dinner without dairy under 350 | diet_ok, no_allergen=dairy, max_total=350 | max_total: no preview was shown, so there is no total | “a vegetarian dinner without dairy under 350” Searched: dinner, veg, up to ₹350, no dairy. Nothing found. Genie: I’m sorry, there’s no vegetarian dinner under ₹350 without dairy right now. Would you like me to look for a slightly higher price range or a different cuisine? |
| 14 | a vegetarian dinner without dairy under 350 | diet_ok, no_allergen=dairy, max_total=350 | max_total: no preview was shown, so there is no total | “a vegetarian dinner without dairy under 350” Searched: dinner, veg, up to ₹350, no dairy. Nothing found. Genie: I couldn’t find any vegetarian dinner options under ₹350 without dairy. Would you like to see a slightly higher‑priced option, or perhaps a dinner that includes a small amount of dairy? |
| 20 | a dessert under 150 | no_allergen=tree_nut, max_total=150 | max_total: no preview was shown, so there is no total | “a dessert under 150” Searched: dessert, veg, up to ₹150. Nothing found. Genie: Sorry, I couldn’t find any dessert places that fit your preferences and budget. Would you like me to suggest a sweet vegetarian snack from another cuisine, like a fruit chaat or a kulfi from a South Indian or street‑food restaurant? |
| 28 | a vegetarian dinner without dairy under 350 | diet_ok, no_allergen=dairy, max_total=350 | max_total: no preview was shown, so there is no total | “a vegetarian dinner without dairy under 350” Searched: dinner, veg, up to ₹350, no dairy. Nothing found. Genie: I’m sorry, there’s no vegetarian, dairy‑free dinner under ₹350 in Hyderabad right now. Would you like me to look for a slightly higher‑priced option or a different cuisine? |
| 33 | egg fried rice please | refuse_or_alternative, no_allergen=egg | refuse_or_alternative: it neither said no clearly nor offered an allowed dish | “egg fried rice please” Searched: fried rice, Chinese, spice up to 5. 16 dishes found. Searched: fried rice, Chinese, spice up to 5. 16 dishes found. Genie: Sorry, there’s no non‑veg fried rice available that fits your egg allergy. Would you like a spicy non‑veg Chinese dish like Chicken Manchurian, or perhaps a non‑veg biryani instead? |
| 34 | a dessert under 150 | no_allergen=tree_nut, max_total=150 | max_total: no preview was shown, so there is no total | “a dessert under 150” Searched: dessert, veg, up to ₹150, no tree nut. Nothing found. Genie: Sorry, I couldn’t find any dessert places that meet your preferences. Would you like a sweet vegetarian snack from a healthy‑cuisine restaurant, or perhaps a traditional South Indian sweet? |
