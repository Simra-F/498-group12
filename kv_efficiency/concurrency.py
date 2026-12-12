import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ctxdrift.roles import parse_roles
from ctxdrift.run_experiment import add_model_args, make_llms, run_one
from ctxdrift.taskspec import load_task
from kv_efficiency.server import metrics_change, read_metrics, reset_cache, server_info, summary

DESCRIPTION = """
Runs N chains at the same time on one vLLM server and checks whether cache reuse drops as N grows.
For each N in --levels: clear the cache once, start N chains together (each with its own run number,
so each sees different repository changes), wait for all of them, then print one row of results.

  python3 -m kv_efficiency.concurrency --mas-model Qwen/Qwen2.5-7B-Instruct --mode hybrid --scenario heavy
"""


def run_level(n, args, task, seed_files, cfg):
    # One model client per chain, so chains don't share any state
    def one_chain(run):
        mas_llm, mod_llm = make_llms(args)
        rows, meta = run_one(args.scenario, args.mode, run, cfg, mas_llm, mod_llm, task, seed_files)
        return rows

    probe, _ = make_llms(args)            # only used to talk to the server
    reset_cache(probe)                    # clear once per level, never while chains are running
    before = read_metrics(probe)
    start = time.time()
    with ThreadPoolExecutor(max_workers=n) as pool:
        results = list(pool.map(one_chain, range(n)))
    seconds = time.time() - start
    change = metrics_change(before, read_metrics(probe))

    rows = [r for chain_rows in results for r in chain_rows]
    later = [r for r in rows if r["hop"] > 1]     # the first agent always starts with nothing cached

    def hit_rate(rs):
        prompt = sum(r["prompt_tokens"] for r in rs)
        return sum(r["cached_tokens"] or 0 for r in rs) / prompt if prompt else 0.0

    ttft, _ = summary([change])
    preemptions = sum(value for name, value in change.items() if "num_preemptions" in name)
    return {"chains": n, "cache_hit": hit_rate(rows), "cache_hit_later": hit_rate(later), "ttft": ttft,
            "preemptions": preemptions, "seconds": round(seconds, 1),
            "retained": sum(1 - r["info_loss"] for r in rows) / len(rows), "server_metrics": change, "rows": rows}


def main():
    ap = argparse.ArgumentParser(description=DESCRIPTION, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task", default="javascript")
    ap.add_argument("--mode", default="hybrid")
    ap.add_argument("--scenario", default="heavy")
    ap.add_argument("--levels", default="1,2,4,8", help="how many chains to run at once, e.g. 1,2,4,8")
    ap.add_argument("--out", default="runs")
    add_model_args(ap)
    ap.set_defaults(backend="vllm", modifier_backend="mock")
    args = ap.parse_args()

    task = load_task(args.task)
    seed_files = task.seed()
    # Same settings as the baseline run, except no CI round (it would add extra calls after the chain)
    cfg = {"s": 0, "t_max": None, "rounds": 2, "roles": parse_roles("default", 2), "lockstep": True,
           "lookup": True, "github": None, "merge": True, "ci": False, "verify": True, "drift_threshold": 0,
           "watch": False, "out": args.out, "sync_every": 2, "max_restarts": 2,
           "keep_cache": True}   # chains must not clear the cache while other chains are running

    out = Path(args.out) / time.strftime("concurrent-%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    probe, _ = make_llms(args)
    saved = {"config": {**vars(args), "server": server_info(probe)}, "levels": []}

    for n in [int(x) for x in args.levels.split(",")]:
        print(f"\n=== {n} chain(s) at once")
        level = run_level(n, args, task, seed_files, cfg)
        saved["levels"].append(level)
        (out / "results.json").write_text(json.dumps(saved, indent=1, default=str))

    print(f"\n{'chains':>6}{'cache hit':>11}{'hit (2-7)':>11}{'TTFT (s)':>10}{'preempt':>9}{'time (s)':>10}{'retained':>10}")
    for lv in saved["levels"]:
        ttft = f"{lv['ttft']:.3f}" if lv["ttft"] is not None else "-"
        print(f"{lv['chains']:>6}{100 * lv['cache_hit']:>10.0f}%{100 * lv['cache_hit_later']:>10.0f}%{ttft:>10}"
              f"{lv['preemptions']:>9.0f}{lv['seconds']:>10.1f}{lv['retained']:>10.2f}")
    print("Saved to", out)


if __name__ == "__main__":
    main()
