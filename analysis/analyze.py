"""Summarize one run's results.json: per-scenario table, overall per mode with standard errors, paired differences
against `none`, retained per role, most-dropped facts, recomputed tokens by prompt section, the ledger (aware) and
the pull requests.

  python3 -m analysis.analyze runs/keepup/engines/<timestamp>
  python3 -m analysis.analyze <run> --tests        # also re-run the task's tests on seed + the system's files
"""
from __future__ import annotations
import argparse
import collections
import glob
import json
import os
import statistics

from ctxdrift.repository.repo import parse_files
from ctxdrift.run_experiment import run_tests
from ctxdrift.repository.taskspec import load_task


def mean_se(xs):
    xs = list(xs)
    if not xs:
        return float("nan"), float("nan")
    m = statistics.mean(xs)
    return m, (statistics.stdev(xs) / len(xs) ** 0.5 if len(xs) > 1 else 0.0)


def chain_stats(rows):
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
            "stale_written": sum(len(r.get("raw_stale_mentions", r["stale_mentions"])) for r in rs),
            "stale_shipped": sum(len(r["stale_mentions"]) for r in rs),
        }
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", nargs="?", help="runs/<timestamp> folder or results.json (default: newest)")
    ap.add_argument("--tests", action="store_true")
    a = ap.parse_args()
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
    print(f"{'scenario':<10}{'mode':<10}{'n':>3}{'retained':>10}{'final':>8}{'stale':>7}{'prompt':>9}{'recomp':>8}{'merged':>8}{'tests':>7}")
    for sc in scenarios:
        for m in modes:
            cs = [v for (s, mm, _), v in chains.items() if s == sc and mm == m]
            fs = [x["feature"] for x in runs if x["scenario"] == sc and x["mode"] == m]
            if not cs:
                continue
            merged = sum(bool(f["merged"]) for f in fs)
            tests = sum(f["tests_pass"] is True for f in fs)
            print(f"{sc:<10}{m:<10}{len(cs):>3}{statistics.mean(c['retained'] for c in cs):>10.3f}"
                  f"{statistics.mean(c['final'] for c in cs):>8.3f}{statistics.mean(c['staleness'] for c in cs):>7.2f}"
                  f"{statistics.mean(c['prompt'] for c in cs):>9.0f}{statistics.mean(c['recomputed'] for c in cs):>8.0f}"
                  f"{merged:>5}/{len(fs):<2}{tests:>4}/{merged:<2}")

    print(f"\n== Overall across {', '.join(changing)} (mean +- standard error over chains)")
    print(f"{'mode':<10}{'n':>3}{'retained':>16}{'final (lead)':>16}{'stale':>7}{'prompt':>9}{'recomp':>8}{'calls':>7}")
    for m in modes:
        cs = [v for (s, mm, _), v in chains.items() if mm == m and s in changing]
        r, rse = mean_se(c["retained"] for c in cs)
        f, fse = mean_se(c["final"] for c in cs)
        print(f"{m:<10}{len(cs):>3}{r:>10.3f} +-{rse:.3f}{f:>10.3f} +-{fse:.3f}{statistics.mean(c['staleness'] for c in cs):>7.2f}"
              f"{statistics.mean(c['prompt'] for c in cs):>9.0f}{statistics.mean(c['recomputed'] for c in cs):>8.0f}"
              f"{statistics.mean(c['calls'] for c in cs):>7.1f}")

    if "raw_stale_mentions" in rows[0]:
        print("\n== Stale names per chain: written by the model -> left after V's name fix")
        for m in modes:
            cs = [v for (s, mm, _), v in chains.items() if mm == m and s in changing]
            print(f"{m:<10}{statistics.mean(c['stale_written'] for c in cs):>6.2f} -> "
                  f"{statistics.mean(c['stale_shipped'] for c in cs):.2f}")

    if "none" in modes:
        print("\n== Paired against the regular system (same scenario and run, so the same modifier changes)")
        print(f"{'mode':<10}{'n':>3}{'retained diff':>18}{'final diff':>18}{'wins/ties/losses':>18}")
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
            print(f"{m:<10}{len(d_ret):>3}{r:>+10.3f}{star(r, rse)} +-{rse:.3f}{f:>+10.3f}{star(f, fse)} +-{fse:.3f}"
                  f"{'/'.join(map(str, w)):>18}")
        print("   * = difference larger than 2 standard errors (paired)")

    print("\n== Retained per subagent (changing scenarios)")
    print(f"{'mode':<10}" + "".join(f"{r:>12}" for r in roles))
    for m in modes:
        cells = []
        for role in roles:
            xs = [1 - r["info_loss"] for r in rows if r["mode"] == m and r["role"] == role and r["scenario"] in changing]
            cells.append(f"{statistics.mean(xs):>12.3f}" if xs else f"{'-':>12}")
        print(f"{m:<10}" + "".join(cells))

    print("\n== Most-dropped facts (share of subagent outputs missing them) and stale names mentioned")
    for m in modes:
        rs = [r for r in rows if r["mode"] == m and r["scenario"] in changing]
        failed = collections.Counter(f for r in rs for f in r.get("failed_facts", []))
        stale = collections.Counter(n for r in rs for n in r.get("stale_mentions", []))
        top = ", ".join(f"{k} {100 * v / len(rs):.0f}%" for k, v in failed.most_common(4))
        st = ", ".join(f"{k} x{v}" for k, v in stale.most_common(3)) or "none"
        print(f"{m:<10} dropped: {top or 'none'}\n{'':<10} stale: {st}")

    if any("recomputed_by_section" in r for r in rows):
        print("\n== Recomputed tokens per chain, by prompt section (changing scenarios)")
        for m in modes:
            rs = [r for r in rows if r["mode"] == m and r["scenario"] in changing]
            n_chains = len({(r["scenario"], r["run"]) for r in rs})
            totals = collections.Counter()
            for r in rs:
                totals.update(r.get("recomputed_by_section", {}))
            parts = [f"{name} {count / n_chains:.0f}" for name, count in totals.most_common()]
            print(f"{m:<10} {', '.join(parts) or '-'}")

    ledger_modes = [m for m in modes if any(r["mode"] == m and "p0_total" in r for r in rows)]
    for m in ledger_modes:
        led = [r for r in rows if r["mode"] == m and "p0_total" in r]
        last = max(r["hop"] for r in led)
        lead = [r for r in led if r["hop"] == last]
        kept = sum(r["p0_shown"] for r in lead) / max(1, sum(r["p0_total"] for r in lead))
        n = len(lead)
        avg = lambda key: statistics.mean(r.get(key, 0) for r in led)
        per_chain = lambda key, rs=led: sum(r.get(key, 0) for r in rs) / n
        print(f"\n== Ledger (mode {m})")
        print(f"core (P0) items reaching the final stage: {100 * kept:.0f}%   items dropped per stage: "
              f"{avg('ledger_dropped'):.1f}   budget used: {avg('ledger_used'):.0f}/{avg('ledger_budget'):.0f} tok"
              + (f"   older text before trimming: {avg('ledger_pool'):.0f} tok" if "ledger_pool" in led[0] else ""))
        print(f"per chain: {per_chain('history_fixes'):.1f} stale names fixed in earlier answers, "
              f"{per_chain('outdated_marked', lead):.1f} outdated items marked at the final stage, "
              f"{per_chain('p0_overflow'):.1f} core-overflow events (core kept in short form), "
              f"{per_chain('rebuilds', lead):.1f} snapshot re-takes")
        print(f"ledger LLM calls per chain: {per_chain('ledger_llm_calls'):.1f}"
              + (f" (labelling unsure items {per_chain('label_calls'):.1f}, behaviour checks "
                 f"{per_chain('behaviour_calls'):.1f})" if "label_calls" in led[0] else ""))
        if "unsure_total" in led[0]:
            print(f"unsure items per stage: {avg('unsure_total'):.1f} (of them did not fit: {avg('unsure_cut'):.1f}, "
                  f"labelled by the LLM: {avg('unsure_labelled'):.1f})   items with a behaviour/signature marker at "
                  f"the final stage: {per_chain('behaviour_marked', lead):.1f}")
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
        line = (f"{x['scenario']:<9}{x['mode']:<10}run {x['run']}: "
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
            if not mas:
                for r in sorted((r for r in rows if (r["scenario"], r["mode"], r["run"]) == (x["scenario"], x["mode"], x["run"])),
                                key=lambda r: r["hop"]):
                    mas.update(parse_files(r["text"], seed))
            ok, why = run_tests({**seed, **mas}, task)
            verdict = "passes" if ok else "cannot run here" if ok is None else "FAILS"
            print(f"      seed + MAS files: {task.test_command} {verdict}"
                  + ("\n      " + why.replace("\n", "\n      ") if why and ok is False else ""))


if __name__ == "__main__":
    main()
