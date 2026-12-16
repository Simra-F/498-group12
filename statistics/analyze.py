from __future__ import annotations
import argparse
import collections
import glob
import json
import os
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ctxdrift.pipeline import parse_files  # noqa: E402
from ctxdrift.run_experiment import run_tests  # noqa: E402
from ctxdrift.taskspec import load_task  # noqa: E402

DESCRIPTION = """Summarize a run_experiment results.json: per-scenario table, overall per mode with standard errors, paired
differences against the regular system, retention per subagent, most-dropped facts, recomputed tokens by prompt
section, and the MAS's PRs.

  python3 statistics/analyze.py                       # newest runs/*/results.json
  python3 statistics/analyze.py runs/20261116-234932  # a specific run
  python3 statistics/analyze.py --tests               # also re-run the task's tests on seed + the MAS's files
"""


def mean_se(xs):
    # Average and standard error of a list of numbers (nan if the list is empty).
    xs = list(xs)
    if not xs:
        return float("nan"), float("nan")
    m = statistics.mean(xs)
    return m, (statistics.stdev(xs) / len(xs) ** 0.5 if len(xs) > 1 else 0.0)


def chain_stats(rows):
    # One summary per chain. A chain is identified by (scenario, mode, run).
    by = collections.defaultdict(list)
    for r in rows:
        by[(r["scenario"], r["mode"], r["run"])].append(r)
    out = {}
    for key, rs in by.items():
        last = max(r["hop"] for r in rs)
        out[key] = {
            "retained": statistics.mean(1 - r["info_loss"] for r in rs),
            "final": statistics.mean(1 - r["info_loss"] for r in rs if r["hop"] == last),
            "staleness": statistics.mean(r["unseen_relevant"] for r in rs),
            "prompt": sum(r["prompt_tokens"] for r in rs),
            "recomputed": sum(r["recomputed_tokens"] for r in rs),
            "calls": len(rs) + sum(r.get("extra_calls", 0) for r in rs),
        }
    return out


def main():
    ap = argparse.ArgumentParser(description=DESCRIPTION, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", nargs="?", help="runs/<timestamp> folder or results.json (default: newest)")
    ap.add_argument("--tests", action="store_true")
    a = ap.parse_args()
    # Use the run given on the command line, or else the newest one.
    path = a.run or sorted(glob.glob("runs/*/results.json"))[-1]
    if os.path.isdir(path):
        path = os.path.join(path, "results.json")
    data = json.load(open(path))
    rows, runs = data["rows"], data["runs"]
    cfg = data.get("config", {})
    task = load_task(cfg.get("task_path") or cfg.get("task") or "javascript")
    roles = list(dict.fromkeys(r for _, r in sorted({(r["hop"], r["role"]) for r in rows})))
    print(f"{path}  task={task.name}  model={data.get('mas_model')}  engine={cfg.get('engine', 'manual')}  "
          f"people changing the repo={cfg.get('contributors', 1)}  lockstep={cfg.get('lockstep')}  chains={len(runs)}")

    chains = chain_stats(rows)
    modes = list(dict.fromkeys(r["mode"] for r in rows))
    scenarios = list(dict.fromkeys(r["scenario"] for r in rows))
    changing = [s for s in scenarios if s != "static"]

    print("\n== Per scenario (mean over runs)")
    print(f"{'scenario':<10}{'mode':<8}{'n':>3}{'retained':>10}{'final':>8}{'stale':>7}{'prompt':>9}{'recomp':>8}{'merged':>8}{'tests':>7}")
    for sc in scenarios:
        for m in modes:
            cs = [v for (s, mm, _), v in chains.items() if s == sc and mm == m]
            fs = [x["feature"] for x in runs if x["scenario"] == sc and x["mode"] == m]
            if not cs:
                continue
            merged = sum(bool(f["merged"]) for f in fs)
            tests = sum(f["tests_pass"] is True for f in fs)
            print(f"{sc:<10}{m:<8}{len(cs):>3}{statistics.mean(c['retained'] for c in cs):>10.3f}"
                  f"{statistics.mean(c['final'] for c in cs):>8.3f}{statistics.mean(c['staleness'] for c in cs):>7.2f}"
                  f"{statistics.mean(c['prompt'] for c in cs):>9.0f}{statistics.mean(c['recomputed'] for c in cs):>8.0f}"
                  f"{merged:>5}/{len(fs):<2}{tests:>4}/{merged:<2}")

    print(f"\n== Overall across {', '.join(changing)} (mean +- standard error over chains)")
    print(f"{'mode':<8}{'n':>3}{'retained':>16}{'final (lead)':>16}{'stale':>7}{'prompt':>9}{'recomp':>8}{'calls':>7}")
    for m in modes:
        cs = [v for (s, mm, _), v in chains.items() if mm == m and s in changing]
        r, rse = mean_se(c["retained"] for c in cs)
        f, fse = mean_se(c["final"] for c in cs)
        print(f"{m:<8}{len(cs):>3}{r:>10.3f} +-{rse:.3f}{f:>10.3f} +-{fse:.3f}{statistics.mean(c['staleness'] for c in cs):>7.2f}"
              f"{statistics.mean(c['prompt'] for c in cs):>9.0f}{statistics.mean(c['recomputed'] for c in cs):>8.0f}"
              f"{statistics.mean(c['calls'] for c in cs):>7.1f}")

    if "none" in modes:
        print("\n== Paired against the regular system (same scenario and run, so the same modifier changes)")
        print(f"{'mode':<8}{'n':>3}{'retained diff':>18}{'final diff':>18}{'wins/ties/losses':>18}")
        for m in modes:
            if m == "none":
                continue
            d_ret, d_fin, w = [], [], [0, 0, 0]
            for (s, mm, run), v in chains.items():
                base = chains.get((s, "none", run))
                if mm != m or s not in changing or not base:
                    continue
                d = v["retained"] - base["retained"]
                d_ret.append(d)
                d_fin.append(v["final"] - base["final"])
                w[0 if d > 0.005 else 1 if d >= -0.005 else 2] += 1
            r, rse = mean_se(d_ret)
            f, fse = mean_se(d_fin)
            star = lambda x, se: "*" if se and abs(x) > 2 * se else " "
            print(f"{m:<8}{len(d_ret):>3}{r:>+10.3f}{star(r, rse)} +-{rse:.3f}{f:>+10.3f}{star(f, fse)} +-{fse:.3f}"
                  f"{'/'.join(map(str, w)):>18}")
        print("   * = difference larger than 2 standard errors (paired)")

    print("\n== Retained per subagent (changing scenarios)")
    print(f"{'mode':<8}" + "".join(f"{r:>12}" for r in roles))
    for m in modes:
        cells = []
        for role in roles:
            xs = [1 - r["info_loss"] for r in rows if r["mode"] == m and r["role"] == role and r["scenario"] in changing]
            cells.append(f"{statistics.mean(xs):>12.3f}" if xs else f"{'-':>12}")
        print(f"{m:<8}" + "".join(cells))

    print("\n== Most-dropped facts (share of subagent outputs missing them) and stale names mentioned")
    for m in modes:
        rs = [r for r in rows if r["mode"] == m and r["scenario"] in changing]
        failed = collections.Counter(f for r in rs for f in r.get("failed_facts", []))
        stale = collections.Counter(n for r in rs for n in r.get("stale_mentions", []))
        top = ", ".join(f"{k} {100 * v / len(rs):.0f}%" for k, v in failed.most_common(4))
        st = ", ".join(f"{k} x{v}" for k, v in stale.most_common(3)) or "none"
        print(f"{m:<8} dropped: {top or 'none'}\n{'':<8} stale: {st}")

    # Which prompt section the cache must recompute (only in runs that recorded it)
    if any("recomputed_by_section" in r for r in rows):
        print("\n== Recomputed tokens per chain, by prompt section (changing scenarios)")
        for m in modes:
            rs = [r for r in rows if r["mode"] == m and r["scenario"] in changing]
            n_chains = len({(r["scenario"], r["run"]) for r in rs})
            totals = collections.Counter()
            for r in rs:
                totals.update(r.get("recomputed_by_section", {}))
            parts = [f"{name} {count / n_chains:.0f}" for name, count in totals.most_common()]
            print(f"{m:<8} {', '.join(parts) or '-'}")

    led = [r for r in rows if r["mode"] == "aware" and "p0_total" in r]
    if led:      # mode aware: did the ledger keep the core items and keep earlier answers up to date?
        last = max(r["hop"] for r in led)
        lead = [r for r in led if r["hop"] == last]
        kept = sum(r["p0_shown"] for r in lead) / max(1, sum(r["p0_total"] for r in lead))
        n = len(lead)
        print("\n== Ledger (mode aware)")
        print(f"core (P0) items reaching the final stage: {100 * kept:.0f}%   items dropped per stage: "
              f"{statistics.mean(r['ledger_dropped'] for r in led):.1f}   budget used: "
              f"{statistics.mean(r['ledger_used'] for r in led):.0f}/{statistics.mean(r['ledger_budget'] for r in led):.0f} tok")
        print(f"per chain: {sum(r['history_fixes'] for r in led) / n:.1f} stale names fixed in earlier answers, "
              f"{sum(r['outdated_marked'] for r in lead) / n:.1f} outdated items marked at the final stage, "
              f"{sum(r['p0_overflow'] for r in led) / n:.1f} core-overflow events, {sum(r['rebuilds'] for r in lead) / n:.1f} "
              f"snapshot re-takes, {sum(r['ledger_llm_calls'] for r in led) / n:.1f} ledger LLM calls")
        print(f"answers with the labelled sections: {100 * statistics.mean(r['labelled_sections'] for r in led):.0f}%")

    print("\n== The MAS's pull requests")
    fs = [x["feature"] for x in runs]
    print(f"opened {sum(bool(f['files']) for f in fs)}/{len(fs)}, merged {sum(bool(f['merged']) for f in fs)} "
          f"(onto the moving main first try: {sum(bool(f.get('merged_first_try')) for f in fs)}, "
          f"after a rebase: {sum(bool(f.get('merged')) and bool(f.get('rebased')) for f in fs)}), "
          f"tests pass {sum(f['tests_pass'] is True for f in fs)}")
    print("Merged first try, per mode: " + ", ".join(
        f"{m} {sum(bool(x['feature'].get('merged_first_try')) for x in runs if x['mode'] == m)}/"
        f"{sum(1 for x in runs if x['mode'] == m)}" for m in modes))
    ci = [f["ci"] for f in fs if f.get("ci")]
    if ci:
        print(f"CI: {sum(c['first_pass'] for c in ci)}/{len(ci)} clean first time, "
              f"{sum(c['retried'] and not c.get('after_retry') for c in ci)} fixed by the retry")
    seed = task.seed() if a.tests else None
    for x in runs:
        f = x["feature"]
        line = (f"{x['scenario']:<9}{x['mode']:<7}run {x['run']}: "
                + (f"files={','.join(f['files'])} merged={f['merged']}{' (rebased)' if f.get('rebased') else ''} "
                   f"tests={f['tests_pass']}"
                   if f["files"] else "no files in the lead's answer (no PR)"))
        if f.get("source") == "workspace":
            line += " (from earlier subagents: the lead wrote no files)"
        if f.get("dropped_symbols"):
            line += f" DELETED existing={f['dropped_symbols']}"
        if f.get("rewrote_tests"):
            line += f" REWROTE tests={f['rewrote_tests']}"
        if f.get("ci"):
            c = f["ci"]
            line += (" CI: passed first time" if c["first_pass"] else
                     f" CI: failed -> retried -> {'clean' if not c.get('after_retry') else 'still failing'}")
        if f.get("stale_in_feature"):
            line += f" stale={f['stale_in_feature']}"
        print(line)
        if a.tests and f["files"]:
            mas = parse_files(x["final_text"], seed)
            if not mas:                           # same rule as run_experiment: fall back to earlier subagents
                for r in sorted((r for r in rows if (r["scenario"], r["mode"], r["run"]) == (x["scenario"], x["mode"], x["run"])),
                                key=lambda r: r["hop"]):
                    mas.update(parse_files(r["text"], seed))
            ok, why = run_tests({**seed, **mas}, task)
            verdict = "passes" if ok else "cannot run here" if ok is None else "FAILS"
            print(f"      seed + MAS files: {task.test_command} {verdict}"
                  + ("\n      " + why.replace("\n", "\n      ") if why and ok is False else ""))


if __name__ == "__main__":
    main()
