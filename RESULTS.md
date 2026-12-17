# Results

All runs: Qwen2.5-7B-Instruct on vLLM (iCRN), JavaScript repository unless stated, moderate/heavy/churn scenarios,
`--lockstep`, 1 person changing the repository, n = 6 chains per setting unless stated.

**How scores work:** every agent output is graded against the repository at the moment that agent started.
**retained** = share of the task's 5 facts the output gets right × (1 − share of names it uses that are stale),
averaged over all agents. **final** is the same score for the lead alone (what ships in the PR). **recomputed** is
the part of the prompt the KV cache couldn't reuse. `*` = gain over `none` larger than 2 standard errors. Details
are in [`ctxdrift/scoring.py`](ctxdrift/scoring.py).

## 1. Manual chain: all modes

lean2 keeps up best and is the cheapest; re-reading the repository (full) or restarting costs more and does worse.

| mode | retained | final | prompt | recomputed |
|---|---|---|---|---|
| none | 0.76 | 0.59 | 27.6k | 7.1k |
| restart | 0.787 | 0.547 | 42.8k | 14.4k |
| full | 0.82–0.84 | 0.68–0.77 | 27.7k | 18.8k |
| aware | 0.885 | 0.91–0.93 | 29k | 14k |
| interval | 0.893 | 0.933 | 28.8k | 8.0k |
| commit | 0.921 | 0.925 | 29.5k | 8.9k |
| **lean2** | **0.96–0.995** | **1.00** | **20k** | **7k** |

## 2. V in every engine

lean2's gain over none is significant in all three engines, and stale names drop from about 1.55 per chain to 0.

| engine | lean2 retained | gain vs none | final | recomputed |
|---|---|---|---|---|
| **manual** | **0.948 ± 0.005** | **+0.179\*** | **1.000** | **6.9k** |
| LangGraph | 0.904 ± 0.024 | +0.113\* | 0.661 | 28–40k |
| LangChain | 0.904 ± 0.024 | +0.112\* | 0.661 | 28–40k |

## 3. LangGraph and LangChain: lean2 vs aware

In the frameworks the ledger replaces the growing shared history, so aware is more accurate, merges every PR and
halves recomputation (both frameworks gave identical numbers).

| | lean2 | **aware** |
|---|---|---|
| retained | 0.904 | **0.924** |
| final | 0.661 | **0.972** |
| PR merged | 50% | **100%** |
| prompt | 29.2k | 28.0k |
| recomputed | 28.4k | **13.3k** |

## 4. Looser staleness bound (s = 3)

When agents may run up to 3 changes behind, aware loses less than lean2 (suggestive at n = 6).

| retained, s = 0 → s = 3 | lean2 | aware |
|---|---|---|
| manual | 0.977 → 0.927 (−0.050) | 0.886 → 0.873 (−0.013) |
| LangGraph | 0.904 → 0.835 (−0.069) | 0.924 → 0.877 (−0.047) |

## 5. Ledger under a tight budget (11 stages, stress scenario, n = 3)

With buckets every core item reaches the final stage; cutting the same budget by recency loses almost all of them
(final scores are within noise).

| | aware@300 | cut@300 | aware@100 | cut@100 |
|---|---|---|---|---|
| core items reaching the final stage, manual | **100%** | 0% | **100%** | 0% |
| core items reaching the final stage, LangGraph | **100%** | 0% | **100%** | 4% |
| final, manual | 0.847 | 0.806 | 0.903 | 0.847 |
| final, LangGraph | 0.903 | 0.958 | 0.903 | 0.903 |

## 6. Languages (lean2, manual, n = 15 per language)

lean2 carries over to every language with no stale names and every PR merged; the final score is lower in Java and
C++, where V sees less (C++ only from headers).

| language | retained | final | prompt | recomputed | cache hit | merged |
|---|---|---|---|---|---|---|
| **JavaScript** | **0.977 ± 0.009** | **0.973 ± 0.015** | 20.8k | 7.9k | 75% | 100% |
| Python | 0.945 ± 0.008 | 0.963 ± 0.020 | 18.3k | 7.8k | 67% | 100% |
| Java | 0.928 ± 0.006 | 0.827 ± 0.038 | 21.6k | 8.8k | 73% | 100% |
| C++ | 0.924 ± 0.012 | 0.836 ± 0.045 | 20.1k | 9.1k | 63% | 100% |

## 7. KV-cache reuse (measured by vLLM)

Every mode except full reuses 60–75% of its prompt from the cache, and our own recompute estimate is within 2–5% of
vLLM's count.

| mode | tokens sent | recomputed (vLLM) | recomputed (our estimate) | cache hit |
|---|---|---|---|---|
| none | 28,059 | 7,956 | 7,641 | 72% |
| full | 28,122 | 18,949 | 17,974 | 33% |
| lean2 | 21,001 | 8,009 | 7,738 | 62% |

## 8. Future work: shared KV components (simulation only)

Caching each group of files once and refreshing it through V costs slightly more than lean2 with few people, but
less as more people change the repository.

| people changing the repository | 1 | 2 | 4 | 8 |
|---|---|---|---|---|
| compute vs lean2, 7-stage chain | +4% | +4% | −3% | −18% |
| compute vs lean2, 13-stage chain | +9% | +4% | −11% | −31% |
