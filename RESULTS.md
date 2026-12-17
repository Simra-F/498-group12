# Results

All runs use Qwen2.5 (open weights), the JavaScript task unless stated, the moderate/heavy/churn scenarios, and
`--lockstep` (people act between agent stages, so every mode faces the same changes). Scores are defined in
`SCORE_CALCULATION.md`. Raw run folders are git-ignored (`runs/`).

Modes named below that are no longer in the code (`v`, `hybrid`, `lean`) were earlier V variants; they can be
recovered from commit `218f269`.

## 1. Keep-up experiments (iCRN, Qwen2.5-7B-Instruct on vLLM, 2026-12-16)

### Manual chain, 1 person (`baselines`, `engines/manual`)

| mode | retained | final | prompt | recomputed |
|---|---|---|---|---|
| **lean2** | **0.96–0.995** | **1.00** | **~20k** | **~7k** |
| hybrid | 0.929 | 0.924 | 31k | – |
| commit | 0.921 | 0.925 | 29.5k | 8.9k |
| lean | 0.897 | 0.906 | 18.7k | 7.5k |
| interval | 0.893 | 0.933 | 28.8k | 8.0k |
| aware | 0.885 | 0.91–0.93 | 28.6–29.5k | 14k |
| full | 0.82–0.84 | 0.68–0.77 | 27.7k | 18.8k |
| restart | 0.787 | 0.547 | 42.8k | 14.4k |
| none | 0.76 | 0.59 | 27.6k | 7.1k |

Ranges cover the two manual runs, which varied.

- **lean2 is the most accurate and the cheapest in a hand-written chain.**
- **Manual runs vary between repeats** (lean2 scored 0.995 in one and 0.959 in the other), so ranges are reported.
- **aware lands in the middle:** it roughly ties lean and interval and beats full, restart and none, but uses about
  45% more prompt and twice the recomputation of lean2. Its earlier-stages block adds about 9k tokens of older
  material and changes at every handoff, which breaks the cache for everything after it.
- **aware's gap opens at the first two stages, before the ledger does any work.**

  | retained per agent | planner | researcher | coder | reviewer | lead |
  |---|---|---|---|---|---|
  | lean2 | 1.000 | 0.967 | 1.000 | 1.000 | 1.000 |
  | aware | 0.733 | 0.739 | 0.972 | 0.944 | 0.906 |

  aware's five-section answer format is the likely cause: its most-dropped fact is `has_test` at 31%, against 0%
  for lean2.
- **aware's extra prompt is not the ledger itself, which uses about 400 tokens.** It comes from passing the 2 most
  recent answers in full, where lean2 passes 1.

### LangGraph and LangChain (`engines`)

| | lean2 | **aware** |
|---|---|---|
| retained | 0.904 | **0.924** |
| final | 0.661 | **0.972** |
| PR merged | 50% | **100%** |
| prompt | 29.2k | 28.0k |
| recomputed | 28.4k | **13.3k** |

- **In the frameworks, aware replaces the growing shared history instead of adding to it.** That raises
  correctness and halves recomputation.
- **lean2's lead returned no files in 3 of 6 chains,** which explains its 50% merge rate.
- **LangGraph and LangChain gave identical numbers,** and repeat runs were identical too. Count this as 6 samples,
  not 12.
- **full and hybrid barely help in the frameworks;** hybrid's gain is not significant.

### V in every engine (`engines`, earlier run, 1 person, 2 runs per scenario, n = 6)

| engine | lean2 retained | gain vs none | final | recomputed |
|---|---|---|---|---|
| **manual** | **0.948 ± 0.005** | **+0.179\*** | **1.000** | **6.9k** |
| LangGraph | 0.904 ± 0.024 | +0.113\* | 0.661 | 28–40k |
| LangChain | 0.904 ± 0.024 | +0.112\* | 0.661 | 28–40k |

- **V's gain over none is significant in all three engines,** and staleness drops from about 1.55 to 0 in every V
  mode.
- **Manual lean2 was best on every measure:** prompt 19.7k, recompute 6.9k, tests 50%.
- **The framework defaults recompute 4–5× more** (about 28–40k against 7–19k for manual). Every agent receives the
  whole message history and the role comes first as the system prompt, so the shared prefix breaks immediately.
- **hybrid in the frameworks gained only +0.035 (not significant), with final 0.478,** the same as none. It adds the
  full snapshot and notes on top of the whole history (45–46k prompt tokens).
- **Framework lean2 merged 50% and passed 0% of tests;** with 2 runs, PR and test numbers are noisy.

### Looser staleness bound, s = 3 (`bounds`)

| retained, s = 0 → s = 3 | lean2 | aware |
|---|---|---|
| manual | 0.977 → 0.927 (−0.050) | 0.886 → 0.873 (−0.013) |
| LangGraph | 0.904 → 0.835 (−0.069) | 0.924 → 0.877 (−0.047) |

| final, s = 0 → s = 3 | lean2 | aware |
|---|---|---|
| manual | 1.00 → 0.94 | ~0.92 → 0.91 |
| LangGraph | 0.66 → 0.64 | 0.97 → 0.91 |

aware loses less when agents may run ahead on stale information. LangGraph aware at s = 3 still beats lean2 at
s = 0 on the final score. With n = 6 this is suggestive, not proven.

Summary of the keep-up runs:
1. **Manual, synchronised:** lean2 is best and cheapest.
2. **Frameworks:** aware is best on accuracy, merge rate and recomputation.
3. **Agents running ahead (s = 3):** aware loses the least everywhere.

### The ledger (mode aware)

| | manual | LangGraph |
|---|---|---|
| core (P0) items reaching the final stage | 100% | 100% |
| items dropped per stage | 0 | 0 |
| stale names fixed in earlier answers, per chain | 2.8 | 3.2 |
| outdated items marked at the final stage | 1.3 | 1.0 |
| ledger LLM calls | 0 | 0 |
| budget used | 393 of 1,753 tokens | 362 of 1,753 tokens |

In these 7-stage chains the budget was never under pressure, so section 2 tests that case.

The tests column was not measured: Node.js was missing on iCRN. `python3 -m analysis.analyze <run> --tests` can
re-run the tests on the saved outputs.

## 2. Ledger stress test (iCRN, Qwen2.5-7B-Instruct, 2026-12-17, `runs/stress/`)

Setup: 11-stage chains (`--rounds 4`) under the `stress` scenario, which includes behaviour changes that keep a
function's name. `--behavior-check` was on and the labelling threshold was 100 tokens. There were 3 runs per
setting. `aware@N` gives the ledger N tokens. `cut@N` is the same budget without buckets: it keeps the newest text.

| | aware@300 | cut@300 | aware@100 | cut@100 |
|---|---|---|---|---|
| core (P0) items reaching the final stage, manual | **100%** | 0% | **100%** | 0% |
| core (P0) items reaching the final stage, LangGraph | **100%** | 0% | **100%** | 4% |
| items dropped per stage | 21–23 | 40–43 | 23–27 | 41–43 |
| final, manual | 0.847 | 0.806 | 0.903 | 0.847 |
| final, LangGraph | 0.903 | 0.958 | 0.903 | 0.903 |
| retained, manual | 0.926 | 0.942 | 0.927 | 0.931 |

- **The window was under real pressure:** 1,400–1,900 tokens of earlier text had to fit into 300 or 100.
- **Buckets keep core items; newest-first cutting loses nearly all of them.** The labelled DECISIONS and FACTS
  lines sit at the end of each answer, so cutting never reaches them.
- **aware@N overruns its budget, which makes this comparison unequal.** Core items are never dropped, only
  shortened, so it used 470 of 273 and 412 of 91 tokens on average (the first stage has no budget, which lowers
  the averages). The 100% vs 0% is a design property, not a result at an equal window.
- **Final scores are within noise at n = 3.** The 2 most recent answers, passed in full, carry the graded facts.
- **Both LLM paths ran on real answers.** The behaviour check made about 2 calls per chain. Labelling was needed in
  1 of 12 constrained chains.
- **The 11-stage LangGraph runs repeat the cost result.** aware recomputed 29k tokens against lean2's 66k, and
  aware@N recomputed 22–24k.
- **The budgets did cut text:** prompt size fell from 55k (aware) to 51–52k (aware@N) in manual and from 56k to
  47–48k in LangGraph.
- **In manual, aware still costs more than lean2 at 11 stages** (55k vs 36k prompt) with no accuracy gain.

## 3. Languages (iCRN, Qwen2.5-7B-Instruct, 2026-12-17, `runs/languages/`)

Setup: `scripts/run_languages.sh`. Manual engine, mode lean2, `--lockstep`, s = 0, 1 person, moderate/heavy/churn,
5 runs per scenario (n = 15 per language). The same Taskbox app and export task in each language.

| language | retained | final | stale | prompt | recomputed | cache hit | 1st merge | merged | tests |
|---|---|---|---|---|---|---|---|---|---|
| **JavaScript** | **0.977 ± 0.009** | **0.973 ± 0.015** | 0 | 20.8k | 7.9k | 75% | 53% | 100% | not measured |
| Python | 0.945 ± 0.008 | 0.963 ± 0.020 | 0 | 18.3k | 7.8k | 67% | 33% | 100% | 27% |
| Java | 0.928 ± 0.006 | 0.827 ± 0.038 | 0 | 21.6k | 8.8k | 73% | 47% | 100% | not measured |
| C++ | 0.924 ± 0.012 | 0.836 ± 0.045 | 0 | 20.1k | 9.1k | 63% | 47% | 100% | 0% |

- **lean2 keeps every language up to date:** no stale names in any output, and every PR merged (after at most one
  rebase).
- **Retention is highest in JavaScript and Python and about 0.05 lower in Java and C++,** where the lead's final
  score drops to about 0.83. This matches what V can see: C++ symbols are tracked only from header declarations, and
  Java code is more verbose. The 7B model is also likely weaker in these languages.
- **Cost is similar across languages** (18–22k prompt, 8–9k recomputed).
- **No `none` baseline was run here,** so there is no gain column; the JavaScript keep-up runs give the paired gain.
- **Tests:** Node.js and the JDK were missing on iCRN, so JavaScript and Java show 0% in the raw output but were not
  measured. Python passed 27%; C++ passed 0%.

## 4. KV-cache baseline (iCRN A100 20 GB slice, vLLM, Qwen2.5-7B, 45 chains)

The prefix cache was cleared before each chain. Cache hits are as reported by vLLM. The run used earlier modes.

| mode | tokens sent | recomputed (vLLM) | recomputed (our estimate) | cache hit | TTFT per call | time per chain |
|---|---|---|---|---|---|---|
| none | 28,059 | 7,956 | 7,641 | 72% | 0.29 s | 152 s |
| full | 28,122 | 18,949 | 17,974 | 33% | 0.61 s | 153 s |
| hybrid | 32,194 | 8,585 | 8,307 | 73% | 0.28 s | 172 s |
| lean | 19,058 | 7,773 | 7,610 | 59% | 0.27 s | 180 s |
| lean2 | 21,001 | 8,009 | 7,738 | 62% | 0.28 s | 187 s |

- **Every mode except `full` reuses 60–75% of its prompt.** `full` breaks the cache because the repository it
  re-reads sits near the top of the prompt.
- **Our text-based recompute estimate (`ctxdrift/agents/kvcache.py`) is within 2–5% of vLLM's count.**
- **Prompt reading is only 1–3% of run time;** generation dominates. With one chain at a time, better caching could
  save only a few seconds per chain.

### KV-cache component swapping (simulation only: future work)

This idea keeps a KV entry per group of repository files, refreshed through V. In a token-cost simulation
calibrated to the measured runs:

| people changing the repository | 1 | 2 | 4 | 8 |
|---|---|---|---|---|
| compute vs lean2, 7-stage chain | +4% | +4% | −3% | −18% |
| compute vs lean2, 13-stage chain | +9% | +4% | −11% | −31% |

lean2's update notes grow with every change and are recomputed each time; component swapping folds changes into
the cached components instead. Retention is untested, and a real implementation needs LMCache-style chunk reuse.

Recomputed tokens per chain by repository size (1 person, 300 simulated chains per scenario, calibrated to the
measured runs: none 7.7k simulated vs 7.7k measured, lean2 7.2k vs 8.0k):

| strategy | repo ×1 | ×10 | ×30 | stale reads |
|---|---|---|---|---|
| none | 7.7k | 34.8k | 95.0k | ~14 |
| full | 18.4k | 138.8k | 417.2k | 0 |
| **lean2** | **7.2k** | **22.3k** | **56.6k** | 0 |
| KV, separate cache per agent + V | 9.8k | 45.2k | 127.2k | 0 |
| KV, shared, refresh on any file change (no V) | 8.5k | 38.8k | 109.9k | 0 |
| KV, shared + V, refresh on every fact change | 8.8k | 35.4k | 97.8k | 0 |
| KV, shared + V, refresh after > 2 changes (bound s) | 7.6k | 25.2k | 65.4k | 0 |
| KV, shared, never refreshed | 6.7k | 21.5k | 55.1k | ~12 |

- **Sharing** saves about 23% against a cache per agent, **V-based invalidation** about 11% against refreshing on
  any file change, and **the staleness bound** another 33% (all at 30× size).
- **A shared cache without refresh is cheapest but reads ~12 stale components per chain;** V removes them.
- **With one person, lean2 stays about 13% cheaper than the best KV design at every size,** because it appends short
  notes instead of replacing content.

Per language (1 person, simulated):

| language | none prompt | lean2 prompt | lean2 saving | lean2 recomputed | best KV recomputed |
|---|---|---|---|---|---|
| JavaScript | 26.9k | 19.4k | −28% | 7.2k | 7.5k (+4%) |
| Python | 22.6k | 16.3k | −28% | 6.7k | 7.0k (+4%) |
| Java | 26.8k | 21.0k | −22% | 7.5k | 7.8k (+4%) |
| C++ | 26.5k | 16.7k | −37% | 6.8k | 7.0k (+3%) |

`none` sees about 12–13 stale reads per chain in every language. KV peak context is only 3–4% smaller than lean2's.
The language runs (`scripts/run_languages.sh`) will measure retention for real.

## 5. Earlier runs (Ollama, then vLLM on a rented A40; earlier modes)

Final (lead) retained, mean over 9 chains, with the paired gain over `none` (`*` = more than 2 standard errors).

| mode | 7B, iCRN 2026-11-17 | 14B, iCRN 2026-11-17 | 7B, A40 2026-11-30 | 14B, A40 2026-11-30 |
|---|---|---|---|---|
| none | 0.63 | 0.48 | 0.73 | 0.60 |
| full | 0.68 (+0.06) | 0.76 (+0.28*) | 0.83 (+0.11) | 0.87 (+0.27*) |
| hybrid | 0.93 (+0.31*) | 0.95 (+0.47*) | 0.93 (+0.21*) | 0.96 (+0.36*) |
| lean | 0.92 (+0.29*) | 0.89 (+0.41*) | 0.96 (+0.23*) | 0.98 (+0.38*) |
| lean2 | 0.97 (+0.34*) | 1.00 (+0.52*) | 0.92 (+0.20*) | 0.80 (+0.20) |
| restart | – | – | 0.84 (+0.12*) | 0.78 (+0.18*) |
| interval | – | – | 0.96 (+0.23*) | 0.92 (+0.32*) |
| commit | – | – | 0.92 (+0.19*) | 0.93 (+0.33*) |

Prompt tokens per chain: none / full / restart about 28–43k, lean2 about 20k.

On the A40 14B run, lean2's lead committed no files in any of its 9 chains.

### 7B, 2026-12-04 (`runs/20261204-214108`, 45 chains, without `--lockstep`)

| mode | retained | final | prompt |
|---|---|---|---|
| none | 0.80 | 0.67 | 28.1k |
| full | 0.88 | 0.75 | 28.0k |
| hybrid | 0.92 | 0.99 | 30.1k |
| lean | 0.92 | 0.86 | 18.2k |
| **lean2** | **0.964 ± 0.011** | **0.97** | **20.6k** |

- **lean2 beat none in all 9 paired chains (9/0/0):** +0.167 retained and +0.298 final, both significant.
- **Researcher retained: lean 0.759, lean2 0.956.** Giving the researcher the relevant code is why lean2 exists.
- Caveats: modes did not face identical changes (the modifier ran in parallel), moderate run 2 had no changes, and
  only 8 of 45 PRs passed tests.

### 7B, manual, 1 person, 2 runs per scenario (before `aware`)

| | retained | final | prompt |
|---|---|---|---|
| none | 0.72–0.85 | 0.25–0.80 | ~28k |
| hybrid | 0.83–0.95 | 0.60–1.00 | 30–34k |
| **lean2** | **0.94–0.96** | **1.00 in all three scenarios** | **~19–20k** |

- **full has zero staleness but retained only 0.75–0.86,** with 2.5× the recomputation (17–21k vs ~7k) and a 27–40%
  cache hit, because rewriting the repository text breaks the prefix.
- **hybrid breaks down on churn** (0.83 retained, 0.60 final): notes about reverts and withdrawn PRs confuse it.
- **lean2's cache hit is lower (66% vs 82% for none) only because its prompts are smaller;** absolute recomputation is
  the same or lower (6.3–7.3k vs 7.2–7.9k).
- **heavy had 0% first-try merges in every mode but 100% after rebase,** so the rebase step works.
