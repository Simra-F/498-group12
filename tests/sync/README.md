# tests/sync

Tests for V, the modes and the ledger.

| file | what it checks |
|---|---|
| `test_source_of_truth.py` | a rename then revert cancels out, cosmetic changes are ignored, PR states, the brief, name fixing, relevance, scoring |
| `test_modes.py` | lean2 beats no sync with no stale names, aware keeps a ledger, `s` works, the restart/interval/commit baselines |
| `test_ledger.py` | core items are never dropped, old answers are brought up to date, the LLM is only called behind its flags |
