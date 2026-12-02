# Request fields for `dsa.py select`

Adapted from create-contract's `references/contract-template.md`, block "`create-contract:requirements`
fields", for this skill's requests. The example below returns a `trace` against the shipped snapshot. A request file is **one JSON object for one need**. The accepted
fields and their forms are owned by `dsa_selection/request_validation.py` (`FIELD_FORMS`,
`UNCHECKED_FIELDS`); an unknown field or a wrong form stops the run with `request_error`.

```json
{
  "id": "dedup-index",
  "summary": "find earlier near-duplicate tickets for each arriving ticket",
  "patterns": ["jaccard-similarity-estimation"],
  "params": {"n": "tickets live in the window"},
  "scale": {"n": 6000000},
  "cost_bounds": [
    {"operation": "query", "measure": "time", "case": "expected", "expr": "log n", "models": []},
    {"operation": null, "measure": "space", "case": "worst", "expr": "n"}
  ],
  "determinism_allowed": ["deterministic", "las_vegas", "monte_carlo"],
  "exactness_allowed": ["exact", "probabilistic_answer"],
  "modes_required": ["streaming"],
  "assumptions_guaranteed": ["hash_uniform"],
  "assumptions_denied": [],
  "stable_required": false,
  "in_place_required": false,
  "distributed": null,
  "weights": {"performance": 0.3, "memory_efficiency": 0.25, "reliability": 0.2, "simplicity": 0.15, "testability": 0.1},
  "loc_budget": 500
}
```

An absent or `null` optional field constrains nothing. Fill only what the need states.

- `patterns` (required): exactly one behavioural pattern id, the need's classified one, as listed by
  `dsa.py patterns --class <class-id>`. Give no `problem` and no `problem_classes`: the pattern fixes the
  class.
- `id`, `summary`, `params` (variable name to meaning), `scale` (variable to expected size): text for the
  record and the agents; not checked against the catalogue.
- `cost_bounds`: a list of `{"operation", "measure", "case", "expr", "models"}`.
  - `operation`: an operation name from the class's `operations` (in the `classes` output), or `null`
    for the whole computation.
  - `measure`: one of time, space, work, span, io, messages, rounds, bits, probes, model_calls, samples.
  - `case`: worst | amortized | whp | expected | average. A worst-case bound is met only by a worst-case
    record; an amortized record never meets a worst-case bound.
  - `expr`: one expression in the bound grammar below. Variables not related by `param_relations` are
    incomparable and fail closed. An expression outside the grammar stops the run with `request_error`
    (`unparseable_bound`), so expand it before writing it.

    | Accepted | Form |
    |---|---|
    | A **sum of monomials** joined by `+`, optionally wrapped in `O(...)` or `Theta(...)` | `V log V + E log V`, `O(n log n)` |
    | A monomial: factors side by side or joined by `*`; `/` divides by the next factor | `k n`, `n*m`, `n^1.5 / log n` |
    | A variable (one identifier) with an optional numeric power | `n`, `n^2`, `n^1.5` |
    | `log`, `log^k`, `loglog` of one variable, with or without parentheses | `log n`, `log^2 n`, `log(n)`, `loglog n` |
    | `alpha` (inverse Ackermann) and `sqrt` | `m alpha(n)`, `sqrt n`, `sqrt(n m)` |
    | A numeric base to a variable power | `2^n n^2` |
    | A constant, which is dropped | `1` for O(1) |

    Not accepted: a parenthesised sum (`(V + E) log V`: write `V log V + E log V`), `-`, `max`/`min`,
    `log` of a product (`log(n m)`: write `log n + log m`), factorials, and a non-variable exponent
    (`2^(n/2)`).
  - `models`: the machine models the bound allows; empty means any sequential model (a PRAM or work-span
    record then does not count).
- `param_relations`: variable to an expression in other variables, for example `{"E": "V^2"}`.
- `determinism_allowed`: any of deterministic, las_vegas, monte_carlo, nondeterministic_scheduling,
  stochastic_model.
- `exactness_allowed`: any of exact, approx_factor, approx_scheme, probabilistic_answer, heuristic,
  not_applicable.
- `modes_required`: every mode the concept must support: offline, online, incremental, decremental,
  fully_dynamic, streaming, parallel, concurrent, distributed, external_memory, persistent, retroactive.
- `assumptions_guaranteed` / `assumptions_denied`: assumption terms the need states true or false (the
  terms appear in `patterns` rows as `assumption_terms`). Record where each term came from in the
  decision record's `request_term_sources`, not in the request.
- `stable_required`, `in_place_required`: `true` only when the need requires it.
- `distributed`: `null`, or `{"timing": ..., "failures": ..., "communication": "message_passing"}`, with
  `timing` synchronous | partially_synchronous | asynchronous and `failures` none | crash | omission |
  byzantine | transient. Any other name fails closed.
- `weights`: keys from `references/tradeoffs.md`, which owns the weighting rule.
- `loc_budget`: the most lines a from-scratch build may take; capped at 500.
