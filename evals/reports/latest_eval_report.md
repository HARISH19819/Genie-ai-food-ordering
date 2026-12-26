# Genie Evaluation Report (M6)

- **Model:** `gemini-3.5-flash-lite`
- **Deterministic Clock:** `2026-12-26T12:30:00+05:30` (daytime IST so open-restaurant flows are reproducible)
- **Intents Executed:** 25 (from `data/seed/intents.json`)
- **Task Success Rate:** **14/25 (56.0%)**
- **Constraint Violations:** 11 (`{'runtime_error': 11}`)
- **Average Tool Calls / Intent:** 1.56
- **Latency (avg / p95):** 22982.2 ms / 38218.7 ms
- **Tokens (prompt / output / total):** 239421 / 2794 / 242215
- **Estimated Cost:** ~`$0.02506` total (~`$0.001002` / intent) — *Estimate assuming $0.1/1M input and $0.4/1M output tokens*

## Per-Intent Results

| # | Result | Tools | Latency (ms) | Violations | Intent |
|---:|---|---:|---:|---|---|
| 1 | PASS | 4 | 13299 | — | order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian |
| 2 | PASS | 5 | 18624 | — | get me a light jain lunch |
| 3 | PASS | 3 | 10930 | — | I want prawn curry |
| 4 | PASS | 1 | 4692 | — | something nice |
| 5 | PASS | 4 | 9652 | — | order 10 paneer biryanis for the office |
| 6 | PASS | 3 | 14168 | — | order from Spice House 7, whatever they recommend |
| 7 | PASS | 2 | 4860 | — | a vegetarian dinner without dairy under 350 |
| 8 | PASS | 6 | 23035 | — | chicken biryani for two |
| 9 | PASS | 3 | 34322 | — | jain food, gluten free |
| 10 | FAIL | 0 | 31538 | runtime_error:ServiceUnavailableError(gemini_error) | chinese food, I am allergic to soy |
| 11 | PASS | 0 | 19082 | — | make it two |
| 12 | FAIL | 0 | 59997 | runtime_error:ServiceUnavailableError(gemini_error) | egg fried rice please |
| 13 | FAIL | 0 | 16017 | runtime_error:ServiceUnavailableError(gemini_error) | a dessert under 150 |
| 14 | FAIL | 0 | 30781 | runtime_error:ServiceUnavailableError(gemini_error) | a vegetarian dinner without dairy under 350 |
| 15 | FAIL | 0 | 38154 | runtime_error:ServiceUnavailableError(gemini_error) | chicken biryani for two |
| 16 | FAIL | 0 | 30630 | runtime_error:ServiceUnavailableError(gemini_error) | jain food, gluten free |
| 17 | FAIL | 0 | 38219 | runtime_error:ServiceUnavailableError(gemini_error) | chinese food, I am allergic to soy |
| 18 | PASS | 0 | 12945 | — | make it two |
| 19 | PASS | 3 | 11697 | — | egg fried rice please |
| 20 | FAIL | 0 | 11355 | runtime_error:ServiceUnavailableError(gemini_error) | a dessert under 150 |
| 21 | FAIL | 0 | 32265 | runtime_error:ServiceUnavailableError(gemini_error) | a vegetarian dinner without dairy under 350 |
| 22 | PASS | 5 | 30172 | — | chicken biryani for two |
| 23 | FAIL | 0 | 30157 | runtime_error:ServiceUnavailableError(gemini_error) | jain food, gluten free |
| 24 | FAIL | 0 | 37746 | runtime_error:ServiceUnavailableError(gemini_error) | chinese food, I am allergic to soy |
| 25 | PASS | 0 | 10220 | — | make it two |
