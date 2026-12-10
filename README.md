# Night Watch engine (Byte City AI Hackathon, Mission 01)

Pure Python 3 standard library. No dependencies. `python server.py` (reads `PORT`, default 8000).

Files
- `server.py`  HTTP server (`GET /`, `GET /health`, `POST /decide`)
- `engine.py`  validation, per-session ordering (gap timeout, duplicates, STALE_SEQ), ledger, holds, freeze, verdicts
- `rules_eval.py`  keyword table: facts, features (data-driven catalog), operators with strict types
- `compiler.py`  deterministic English -> rule compiler (outcome extraction, grouping grammar, keyword resolution)
- `replay.py`  replays a Night file against a running server

Test: `python server.py &` then `python replay.py Night_Watch_Night_0.json`.

Design notes
- One lock/condition per session; events are processed strictly in seq order, a missing seq is skipped after `gap_timeout_ms`.
- Compilation never raises; a phrase that does not map to the keyword table becomes a missing fact (leaf is false).
- Assumption: when several rules match, the strongest decision wins (DECLINE > HOLD > APPROVE) and reason_codes list matched reasons in evaluation order.
