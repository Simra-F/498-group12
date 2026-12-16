"""Compare several runs side by side: manual vs LangGraph vs LangChain, 1 vs several people changing the repository,
and different languages. One row per (task, engine, people, mode), over the changing scenarios.

  python3 statistics/compare.py runs/A runs/B runs/C            # or: python3 statistics/compare.py runs/*
  python3 statistics/compare.py runs/* --csv keepup.csv          # also write the table for plotting

Columns: retained / final (mean +- standard error over chains), the paired gain over `none` in the same run
(* = more than 2 standard errors), staleness, prompt / recomputed tokens per chain, measured cache hit rate
(vLLM / llama.cpp only), and whether the MAS's PR merged onto the moving main first try / after one rebase.
"""
from __future__ import annotations
import argparse
import csv
import json
import os
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analyze import chain_stats, mean_se  # noqa: E402


def load(path):
    p = Path(path)
    p = p / "results.json" if p.is_dir() else p
    data = json.loads(p.read_text())
    cfg = data.get("config", {})
    return {"path": str(p.parent), "rows": data["rows"], "runs": data["runs"], "task": cfg.get("task", "javascript"),
            "engine": cfg.get("engine", "manual"), "people": cfg.get("contributors", 1),
            "lockstep": cfg.get("lockstep"), "model": data.get("mas_model")}


def table(run):
    rows, runs = run["rows"], run["runs"]
    chains = chain_stats(rows)
    changing = [s for s in dict.fromkeys(r["scenario"] for r in rows) if s != "static"]
    out = []
    for mode in dict.fromkeys(r["mode"] for r in rows):
        keys = [k for k in chains if k[1] == mode and k[0] in changing]
        if not keys:
            continue
        cs = [chains[k] for k in keys]
        ret, ret_se = mean_se(c["retained"] for c in cs)
        fin, fin_se = mean_se(c["final"] for c in cs)
        gain = [chains[k]["retained"] - chains[(k[0], "none", k[2])]["retained"] for k in keys
                if (k[0], "none", k[2]) in chains and mode != "none"]
        g, g_se = mean_se(gain) if gain else (float("nan"), float("nan"))
        rs = [r for r in rows if r["mode"] == mode and r["scenario"] in changing]
        prompt = sum(r["prompt_tokens"] for r in rs)
        cached = [r.get("cached_tokens") for r in rs if r.get("cached_tokens") is not None]
        fs = [x["feature"] for x in runs if x["mode"] == mode and x["scenario"] in changing]
        pct = lambda key: 100 * sum(bool(f.get(key)) for f in fs) / max(1, len(fs))
        out.append({
            "task": run["task"], "engine": run["engine"], "people": run["people"], "mode": mode, "n": len(cs),
            "retained": ret, "retained_se": ret_se, "final": fin, "final_se": fin_se,
            "gain_vs_none": g, "gain_se": g_se, "gain_sig": bool(gain) and g_se > 0 and abs(g) > 2 * g_se,
            "stale": statistics.mean(c["staleness"] for c in cs),
            "prompt": statistics.mean(c["prompt"] for c in cs), "recomputed": statistics.mean(c["recomputed"] for c in cs),
            "cache_hit": (100 * sum(cached) / max(1, prompt)) if cached else None,
            "merged_first": pct("merged_first_try"), "merged": pct("merged"), "tests": pct("tests_pass"),
            "path": run["path"],
        })
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+", help="runs/<timestamp> folders or results.json files")
    ap.add_argument("--csv", help="also write the table to this CSV file")
    a = ap.parse_args()
    allrows = []
    for p in a.runs:
        if os.path.isdir(p) and not os.path.exists(os.path.join(p, "results.json")):
            continue
        allrows += table(load(p))
    rank = lambda seq, x: seq.index(x) if x in seq else len(seq)
    allrows.sort(key=lambda r: (r["task"], r["people"], rank(["manual", "langgraph", "langchain"], r["engine"]),
                                rank(["none", "full", "v", "drift", "hybrid", "lean", "lean2", "aware", "restart", "interval", "commit"], r["mode"])))
    print(f"{'task':<11}{'engine':<10}{'ppl':>4} {'mode':<9}{'n':>3}{'retained':>15}{'final':>15}{'gain vs none':>16}"
          f"{'stale':>7}{'prompt':>8}{'recomp':>8}{'cache':>7}{'1st merge':>10}{'merged':>8}{'tests':>7}")
    last = None
    for r in allrows:
        group = (r["task"], r["people"])
        if last and group != last:
            print()
        last = group
        gain = "" if r["mode"] == "none" or r["gain_vs_none"] != r["gain_vs_none"] else \
            f"{r['gain_vs_none']:+.3f}{'*' if r['gain_sig'] else ' '}+-{r['gain_se']:.3f}"
        cache = "-" if r["cache_hit"] is None else f"{r['cache_hit']:.0f}%"
        print(f"{r['task']:<11}{r['engine']:<10}{r['people']:>4} {r['mode']:<9}{r['n']:>3}"
              f"{r['retained']:>8.3f}+-{r['retained_se']:.3f}{r['final']:>8.3f}+-{r['final_se']:.3f}{gain:>16}"
              f"{r['stale']:>7.2f}{r['prompt']:>8.0f}{r['recomputed']:>8.0f}{cache:>7}"
              f"{r['merged_first']:>9.0f}%{r['merged']:>7.0f}%{r['tests']:>6.0f}%")
    print("\n* = gain over `none` larger than 2 standard errors (paired: same scenario, run and repository changes)")
    if a.csv:
        with open(a.csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(allrows[0]))
            w.writeheader()
            w.writerows(allrows)
        print("Wrote", a.csv)


if __name__ == "__main__":
    main()
