# The twelve rated characteristics (request `weights` keys)

Adapted from create-contract's `references/tradeoffs.md`. Vocabulary from *Fundamentals of Software
Architecture* (Richards & Ford, ch. 4-6; ids from the book's tables, ratings adapted to algorithm level).
Every catalogue concept rates each characteristic 1-5 (`characteristics`): 1 = the design works against
it, 3 = neutral or depends on the caller, 5 = primary strength.

| Key | FSA | Rate by |
|---|---|---|
| performance | OP-03 | time cost at the expected size **and** the tail case |
| scalability | OP-07 | growth curve as n grows; bounded memory |
| memory_efficiency | OP-10 | auxiliary space and constant factors |
| robustness | OP-06 | typed outcome on empty, maximal, malformed, boundary input |
| reliability | OP-05 | deterministic, total, order-independent results |
| fault_tolerance | OP-09 | one bad element or node fails locally, siblings unaffected |
| recoverability | OP-04 | resumable or idempotent after a crash mid-operation |
| simplicity | ST-13 | concepts a reader must hold; implementation LOC |
| testability | ST-11 | pure, injectable inputs, observable outputs, an oracle exists |
| parallelism | none | work and span; parallel speed-up available |
| cache_locality | none | sequential access, I/O and cache-oblivious behaviour |
| dynamism | none | supports inserts, deletes or online input without rebuild |

## The weighting rule

- `weights` maps some of these keys to numbers: each finite and non-negative, with a positive sum
  (`dsa.py select` rejects anything else as `request_error`, `invalid_weights`).
- Weight only what the need cares about. Put most of the weight on its top three characteristics
  (together at least 0.6 of the sum) and leave out any that ordinary good coding already satisfies.
- A key outside this table rates nothing: every concept is `unresolved` on it, so never invent one.
- The score ranks eligible concepts as evidence for the judges; it never decides alone.
