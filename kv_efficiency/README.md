# kv_efficiency: KV-cache baseline on vLLM

Before adding something like KVFlow (Pan et al., NeurIPS 2025), we wanted to know how much of each agent's prompt a real server already reuses from its prefix cache, and whether that reuse actually affects run time.

- `prefix.py` estimates how many tokens must be recomputed, split by prompt section. The pipeline uses it.
- `server.py` (vLLM only) clears the prefix cache before each chain, reads cache hits, time to first token (TTFT) and preemptions from `/metrics`, and saves the server settings with the results.
- `concurrency.py` runs several chains at the same time for the concurrency experiment below.

## Setup

We ran Qwen2.5-7B-Instruct on vLLM 0.35.0 (iCRN, A100 20 GB slice, 16k context). The grid was the JavaScript task × 5 modes × 3 scenarios (moderate, heavy, churn) × 3 runs, so 45 chains. We used lockstep mode with a mock modifier, so each mode saw the same repository changes and only the agents used the GPU. The cache was cleared before every chain, and the first agent of each chain reused nothing, as expected.

```bash
VLLM_SERVER_DEV_MODE=1 vllm serve Qwen/Qwen2.5-7B-Instruct \
  --enable-prompt-tokens-details --max-model-len 16384 --gpu-memory-utilization 0.90

python3 -u -m ctxdrift.run_experiment --task javascript --backend vllm --mas-model Qwen/Qwen2.5-7B-Instruct \
  --modifier-backend mock --lockstep --runs 3 --s 0 --t-max -1 \
  --modes none,full,hybrid,lean,lean2 --scenarios moderate,heavy,churn
```

## Results

Averages per chain over all scenarios. Cache hits come from vLLM itself; the per-request counts and the server's `/metrics` agreed.

| Mode | Tokens sent | Recomputed (vLLM) | Recomputed (our estimate) | Cache hit | TTFT per call | Time per chain |
|---|---|---|---|---|---|---|
| none | 28,059 | 7,956 | 7,641 | 72% | 0.29 s | 152 s |
| full | 28,122 | 18,949 | 17,974 | 33% | 0.61 s | 153 s |
| hybrid | 32,194 | 8,585 | 8,307 | 73% | 0.28 s | 172 s |
| lean | 19,058 | 7,773 | 7,610 | 59% | 0.27 s | 180 s |
| lean2 | 21,001 | 8,009 | 7,738 | 62% | 0.28 s | 187 s |

## What we found

Our prompts already reuse most of the cache. Every mode except `full` reuses around 60–75% of its prompt, and later agents in the chain often reach 80–90%.

`full` is the expensive one. It recomputes about 2.4× more tokens and takes twice as long to read each prompt, because the version number sits near the top of the prompt and changes whenever the repository does. Our V-based modes avoid this by appending updates after an unchanged snapshot: `hybrid` sends 15% more tokens than `none` but recomputes only 8% more.

`lean` sends about a third fewer tokens, but recomputes roughly the same amount as `none`. The tokens it drops were already being reused for free, so its benefit is shorter prompts and better accuracy, not less GPU work.

Our text-based estimate holds up. It is within 2–5% of what vLLM reports, so the earlier runs that relied on it are trustworthy on this point.

The main takeaway is that prompt reading is only 1–3% of the run time; almost all the time goes to generating answers. With one chain at a time, better caching (KVFlow included) could save a few seconds per chain at most.

## Limitations

We only ran one chain at a time, so GPU memory never filled up and nothing was evicted. That is exactly the case KVFlow is built for, so this run doesn't rule it out. The sample is also small: one task, one 7B model, three runs per setting, at temperature 0.2. The split of recomputed tokens by prompt section is our estimate, since vLLM doesn't report which part of the prompt was reused. Timings aren't directly comparable with our earlier Ollama runs, which used a 4-bit model and a real modifier.

## Next: concurrency experiment (in progress)

The baseline never filled GPU memory, so it can't tell us whether KVFlow would help. This experiment can. We run 1, 2, 4 and 8 chains at the same time on one server and check whether later agents lose their cache reuse as memory fills up. If they do, vLLM is throwing away work the next agent still needs, which is the problem KVFlow solves. If they don't, KVFlow isn't needed for our system.

`concurrency.py` clears the cache once per level, then starts the chains together, each with its own run number so each sees different repository changes. Chains don't clear the cache themselves here, since that would wipe the others' work. For each level it reports the cache hit rate (overall and for agents 2–7, since the first agent always starts empty), TTFT, preemptions (vLLM ran out of cache memory and paused a request), wall time and retained facts. We run it twice: once with the normal cache, and once with a cache shrunk on purpose (`--num-gpu-blocks-override 1500`, about 24k tokens) to imitate a busier GPU.

```bash
python3 -u -m kv_efficiency.concurrency --mas-model Qwen/Qwen2.5-7B-Instruct --mode hybrid --scenario heavy --levels 1,2,4,8
```

We tested the script against a small fake vLLM server; it has not been run on a real GPU yet. All chains share the same task, so the start of every prompt can be reused across chains. That is realistic for one team working on one repository, but it makes reuse look better than it would across different projects.

## Other next steps

- Move the version number and role-specific files to the end of the prompt. Two avoidable cache breaks show up in `full` and `lean` because of these.
- Repeat with a larger model, where prompt reading takes a bigger share of the time.
