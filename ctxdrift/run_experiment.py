"""Run the multi-agent system on one feature while one or more people change the same repository, for every
scenario x run x mode, and save results.json plus graphs to runs/<timestamp>/.

At the end the system's pull request gets one CI round and is merged into the moving main; if it conflicts, the lead
gets one rebase round on main as it is now. The repository's tests then run on the result.

  python -m ctxdrift.run_experiment --mas-model Qwen/Qwen2.5-7B-Instruct --modes none,lean2,aware --lockstep
  python -m ctxdrift.run_experiment --engine langgraph --contributors 2 ...     # LangGraph, two people at once
  python -m ctxdrift.run_experiment --backend mock --runs 1                       # offline smoke run
"""
from __future__ import annotations
import argparse
import json
import os
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from github_modifier.modifier import Crowd, HopClock, Truth
from github_modifier.scenarios import LEVELS

from ctxdrift.agents.frameworks import ENGINES, require_frameworks, run_framework_chain
from ctxdrift.agents.kvcache import metrics_change, read_metrics, reset_cache, server_info, summary
from ctxdrift.sync.ledger import RULES as LEDGER_RULES
from ctxdrift.agents.llm import BACKENDS, LLM
from ctxdrift.agents.pipeline import run_chain
from ctxdrift.repository.repo import LocalRepo, parse_files
from ctxdrift.agents.roles import parse_roles
from ctxdrift.repository.symbols import TEST_PATH, extract, mentions
from ctxdrift.sync.handoff import FRAMEWORK_MODES, MODES, ledger_variant
from ctxdrift.repository.taskspec import Task, available, load_task

FAIL_WORDS = ("not ok", "Error", "error:", "expected", "actual", "FAILED", "failed", "AssertionError", "Exception", "assert ")
REBASE_PROBLEM = ("Other contributors merged changes to main while you worked, and your pull request now conflicts "
                  "with them ({files}). Start from each file AS IT IS ON MAIN NOW (shown below), re-apply the feature "
                  "on top of it, keep every existing function and use the names that exist on main now.")


def run_tests(files: dict, task: Task):
    """(passed, failure lines) for the task's test command on these files; (None, reason) if it cannot run here."""
    if not task.tests_available():
        return None, f"test runner not available ({', '.join(task.test_requires) or task.test_command or 'none'})"
    with tempfile.TemporaryDirectory() as d:
        for path, text in files.items():
            f = Path(d) / path
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)
        try:
            p = subprocess.run(task.shell_test_command(), shell=True, cwd=d, capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired:
            return False, f"{task.test_command} timed out"
        out = (p.stdout + p.stderr).replace(str(Path(d).resolve()) + "/", "").replace(d + "/", "")
        lines = [l.strip() for l in out.splitlines() if any(k in l for k in FAIL_WORDS)]
        return p.returncode == 0, "\n".join(lines[:12])


def ci_problems(current: dict, changes: dict, task: Task) -> list:
    """What CI flags on the pull request: deleted symbols, rewritten tests, failing tests."""
    out = []
    dropped = sorted(set(extract({p: current[p] for p in changes if p in current})) - set(extract(changes)))
    if dropped:
        out.append(f"Your edited files delete existing functions/constants: {', '.join(dropped)}. "
                   "Output each edited file COMPLETE, keeping them.")
    rewrote = sorted(p for p in changes if TEST_PATH.search(p) and p in current)
    if rewrote:
        out.append(f"Do not rewrite existing test files ({', '.join(rewrote)}); put new tests in a new test file.")
    ok, why = run_tests({**current, **changes}, task)
    if ok is False:
        out.append(f"{task.test_command} fails:\n" + why)
    return out


def _files_block(files: dict) -> str:
    return "\n\n".join(f"{p}\n```\n{t}\n```" for p, t in files.items())


def ci_retry(llm, current: dict, changes: dict, problems: list, task: Task) -> dict:
    """One fix-up round: the lead sees the CI failures and the files on main, and fixes its pull request."""
    prompt = (f"### TASK\n{task.text}\n\n### CI FAILED ON YOUR PULL REQUEST\n" + "\n".join(f"- {x}" for x in problems)
              + "\n\n### THOSE FILES ON MAIN NOW\n" + _files_block({p: current[p] for p in changes if p in current})
              + "\n\n### YOUR PULL REQUEST\n" + _files_block(changes)
              + "\n\n### YOUR ROLE\nLEAD. Fix the pull request so CI passes. Output every changed file COMPLETE, "
                "each preceded by its path on its own line and followed by a fenced code block.")
    text, _ = llm.chat(task.system_prompt, prompt, agent="lead-ci")
    return {**changes, **parse_files(text, current)}


def merge_with_rebase(llm, repo, pr, changes, task, title, rebase=True) -> tuple:
    """Merge the PR; on a conflict the lead rebases it once onto main. Returns (merged, changes, pr, info)."""
    if repo.merge_pr(pr):
        return True, changes, pr, {"first_try": True, "rebased": False}
    if not rebase:
        return False, changes, pr, {"first_try": False, "rebased": False}
    repo.close_pr(pr)
    now = repo.files()
    problem = REBASE_PROBLEM.format(files=", ".join(sorted(p for p in changes if p in now)) or "new files")
    changes = ci_retry(llm, now, changes, [problem], task)
    pr = repo.open_pr(f"{title} (rebased)", "Rebased onto main by the multi-agent system.", changes,
                      author="taskbox-mas", base=repo.checkpoint())
    return repo.merge_pr(pr), changes, pr, {"first_try": False, "rebased": True, "main": now}


def run_one(scenario, mode, run, cfg, mas_llm, mod_llm, task=None, seed_files=None):
    """One chain. cfg keys: s, rounds, roles, lockstep, engine, contributors, behavior_check, label_fallback,
    sync_every, max_restarts, github, merge, ci, rebase, verify, keep_cache."""
    task = task if isinstance(task, Task) else load_task(task or "javascript")
    seed_files = seed_files or task.seed()
    if cfg.get("github"):
        from github_modifier.github_repo import GitHubRepo
        repo = GitHubRepo(cfg["github"])
        repo.reset(seed_files, task.display_name)
    else:
        repo = LocalRepo(seed_files)
    truth = Truth(extract(seed_files), task.facts)
    clock = HopClock(0.05 if mas_llm.backend == "mock" else 20.0)
    verify = None
    if cfg.get("verify", mas_llm.backend != "mock") and task.tests_available():
        verify = lambda files: run_tests(files, task)[0]
    people = Crowd(cfg.get("contributors", 1), repo, truth, LEVELS[scenario], task, mod_llm, seed=run, clock=clock,
                   verify=verify)
    engine = cfg.get("engine", "manual")
    base = repo.checkpoint()
    if not cfg.get("keep_cache"):
        reset_cache(mas_llm)
    metrics_before = read_metrics(mas_llm)
    if not cfg.get("lockstep"):
        people.start()
    try:
        engine_mode, budget, cut = ledger_variant(mode)
        options = dict(mode=engine_mode, s=cfg.get("s", 0), rounds=cfg.get("rounds", 2), roles=cfg.get("roles"),
                       system=task.system_prompt, lockstep=people if cfg.get("lockstep") else None, clock=clock,
                       rules_file=task.rules_file, behavior_check=cfg.get("behavior_check", False),
                       label_fallback=cfg.get("label_fallback", True), ledger_budget=budget, ledger_cut=cut,
                       sync_every=cfg.get("sync_every", 2), max_restarts=cfg.get("max_restarts", 2))
        if engine == "manual":
            rows, final = run_chain(mas_llm, repo, task.text, truth, task.keywords, task.focus, **options)
        else:
            rows, final = run_framework_chain(engine, mas_llm, repo, task.text, truth, task.keywords, task.focus,
                                              **options)
    finally:
        people.stop()
    server_metrics = metrics_change(metrics_before, read_metrics(mas_llm))

    feature = {"files": [], "merged": None, "merged_first_try": None, "rebased": False, "tests_pass": None,
               "stale_in_feature": [], "source": None, "dropped_symbols": []}
    current = repo.files()
    changes = parse_files(final, current)
    feature["source"] = "lead" if changes else None
    if not changes:
        for r in rows:
            changes.update(parse_files(r["text"], current))
        feature["source"] = "workspace" if changes else None
    if changes and cfg.get("ci"):
        problems = ci_problems(current, changes, task)
        feature["ci"] = {"first_pass": not problems, "retried": bool(problems),
                         "problems": [x.splitlines()[0][:160] for x in problems]}
        if problems:
            changes = ci_retry(mas_llm, current, changes, problems, task)
            feature["ci"]["after_retry"] = [x.splitlines()[0][:160] for x in ci_problems(current, changes, task)]
    if changes:
        title = f"{task.feature_title} ({scenario}, mode={mode}, run {run})"
        pr = repo.open_pr(title, "Opened by the multi-agent system.", changes, author="taskbox-mas", base=base)
        if cfg.get("merge", True):
            merged, changes, pr, info = merge_with_rebase(mas_llm, repo, pr, changes, task, title,
                                                          rebase=cfg.get("rebase", True))
            feature.update(merged=merged, merged_first_try=info["first_try"], rebased=info["rebased"])
            if merged:
                feature["tests_pass"] = run_tests(repo.files(), task)[0]
            current = info.get("main", current)
        feature["pr"] = pr
        feature["files"] = sorted(changes)
        before = extract({p: current[p] for p in changes if p in current})
        feature["dropped_symbols"] = sorted(set(before) - set(extract(changes)))
        feature["rewrote_tests"] = sorted(p for p in changes if TEST_PATH.search(p) and p in current)
        stale = truth.snapshot()["stale"]
        feature["stale_in_feature"] = sorted(n for n in stale if mentions(n, "\n".join(changes.values())))
    n = cfg.get("contributors", 1)
    for r in rows:
        r.update(scenario=scenario, mode=mode, run=run, task=task.name, engine=engine, contributors=n)
    return rows, {"scenario": scenario, "mode": mode, "run": run, "task": task.name, "engine": engine,
                  "contributors": n, "modifier_log": people.log, "repo_events": len(repo.events),
                  "feature": feature, "final_text": final, "server_metrics": server_metrics}


def summarize(rows, meta):
    cached = any(r.get("cached_tokens") is not None for r in rows)
    print(f"\n{'scenario':<10}{'mode':<10}{'retained':>9}{'final':>7}{'staleness':>10}{'refreshes':>10}"
          f"{'prompt tok':>11}{'recomputed':>11}" + (f"{'cache hit':>10}" if cached else "")
          + f"{'1st merge':>10}{'merged':>8}{'tests ok':>9}")
    for sc, mode in dict.fromkeys((r["scenario"], r["mode"]) for r in rows):
        rs = [r for r in rows if r["scenario"] == sc and r["mode"] == mode]
        ms = [m["feature"] for m in meta if m["scenario"] == sc and m["mode"] == mode]
        n_runs = len({r["run"] for r in rs})
        last = max(r["hop"] for r in rs)
        pct = lambda key: (f"{100 * sum(bool(f.get(key)) for f in ms) / len(ms):.0f}%"
                           if any(f.get(key) is not None for f in ms) else "-")
        hit = ""
        if cached:
            c = sum(r.get("cached_tokens") or 0 for r in rs)
            hit = f"{100 * c / max(1, sum(r['prompt_tokens'] for r in rs)):>9.0f}%"
        print(f"{sc:<10}{mode:<10}{statistics.mean(1 - r['info_loss'] for r in rs):>9.2f}"
              f"{statistics.mean(1 - r['info_loss'] for r in rs if r['hop'] == last):>7.2f}"
              f"{statistics.mean(r['unseen_relevant'] for r in rs):>10.2f}"
              f"{sum(r['refreshed'] for r in rs) / n_runs:>10.1f}"
              f"{sum(r['prompt_tokens'] for r in rs) / n_runs:>11.0f}{sum(r['recomputed_tokens'] for r in rs) / n_runs:>11.0f}"
              f"{hit}{pct('merged_first_try'):>10}{pct('merged'):>8}{pct('tests_pass'):>9}")
    print("  1st merge = merged onto the moving main without a rebase; merged = after at most one rebase")
    if any(m.get("server_metrics") for m in meta):
        print(f"\n{'scenario':<10}{'mode':<10}{'TTFT (s)':>10}{'server hit':>11}")
        for sc, mode in dict.fromkeys((m["scenario"], m["mode"]) for m in meta):
            ttft, hit_rate = summary([m.get("server_metrics", {}) for m in meta if m["scenario"] == sc and m["mode"] == mode])
            print(f"{sc:<10}{mode:<10}{'-' if ttft is None else f'{ttft:.3f}':>10}"
                  f"{'-' if hit_rate is None else f'{100 * hit_rate:.0f}%':>11}")


def make_llms(a):
    mas = LLM(a.mas_model, a.backend, a.base_url, max_tokens=a.max_tokens, temperature=a.temperature)
    mod = LLM(a.modifier_model or a.mas_model, a.backend, a.base_url, max_tokens=300, temperature=a.temperature)
    return mas, mod


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task", default="javascript", help=f"task name or YAML path ({', '.join(available())})")
    ap.add_argument("--scenarios", default="moderate,heavy,churn", help=f"from: {', '.join(LEVELS)}")
    ap.add_argument("--modes", default="none,lean2,aware",
                    help=f"from: {', '.join(MODES)}; stress test: aware@N (ledger budget N tokens), cut@N (no buckets)")
    ap.add_argument("--engine", choices=ENGINES, default="manual",
                    help=f"manual (our orchestrator), langgraph or langchain (modes {', '.join(FRAMEWORK_MODES)})")
    ap.add_argument("--contributors", type=int, default=1, help="people changing the repository at the same time")
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--lockstep", action="store_true",
                    help="people act between agents (every mode sees identical changes) instead of in parallel")
    ap.add_argument("--s", type=float, default=0.0, help="staleness bound: update an agent once > s relevant changes are unseen")
    ap.add_argument("--rounds", type=int, default=2, help="coder/reviewer rounds")
    ap.add_argument("--roles", default="default", help="default | short | long | comma list (name or name:class)")
    ap.add_argument("--sync-every", type=int, default=2, help="mode interval: deliver V's updates every k agents")
    ap.add_argument("--max-restarts", type=int, default=2, help="mode restart: at most this many restarts per chain")
    ap.add_argument("--behavior-check", action="store_true",
                    help="aware: ask the model (one short call per symbol) whether a body-only change breaks earlier notes")
    ap.add_argument("--ledger-llm-threshold", type=int, default=None,
                    help="aware: label unsure ledger items with the model only above this many tokens to cut (default 300)")
    ap.add_argument("--no-label-fallback", action="store_true", help="aware: never ask the model to label ledger items")
    ap.add_argument("--no-rebase", action="store_true", help="no rebase round when the PR conflicts with main")
    ap.add_argument("--no-merge", action="store_true", help="open the PR but do not merge it")
    ap.add_argument("--no-ci", action="store_true", help="skip the CI round")
    ap.add_argument("--no-verify", action="store_true", help="let people's commits land even if they break the tests")
    ap.add_argument("--github", nargs="?", const="", default=None,
                    help="run on the real GitHub sandbox: OWNER/NAME, or bare --github for the task's `repo`")
    ap.add_argument("--out", default="runs")
    g = ap.add_argument_group("model")
    g.add_argument("--backend", choices=BACKENDS, help="vllm (default) or mock (offline)")
    g.add_argument("--base-url", help="vLLM server (default http://localhost:8000/v1)")
    g.add_argument("--mas-model", help="e.g. Qwen/Qwen2.5-7B-Instruct ($MODEL)")
    g.add_argument("--modifier-model", help="model of the people changing the repository (default: --mas-model)")
    g.add_argument("--max-tokens", type=int, default=1500)
    g.add_argument("--temperature", type=float, default=0.2)
    a = ap.parse_args(argv)

    task = load_task(a.task)
    if a.github == "":
        a.github = os.getenv("GITHUB_REPO") or task.repo
        if not a.github:
            ap.error(f"{task.path} has no `repo`; pass --github OWNER/NAME")
    modes = [m.strip() for m in a.modes.split(",") if m.strip()]
    allowed = MODES if a.engine == "manual" else FRAMEWORK_MODES
    bad = [m for m in modes if ledger_variant(m)[0] not in allowed]
    if bad:
        ap.error(f"mode(s) {bad} not available for --engine {a.engine}; choose from {', '.join(allowed)}")
    if a.engine != "manual":
        require_frameworks(a.engine)
    if a.contributors < 1:
        ap.error("--contributors must be at least 1")
    scenarios = [x.strip() for x in a.scenarios.split(",") if x.strip()]
    if [x for x in scenarios if x not in LEVELS]:
        ap.error(f"unknown scenario; choose from {', '.join(LEVELS)}")
    if a.ledger_llm_threshold is not None:
        LEDGER_RULES["llm_unsure_tokens"] = a.ledger_llm_threshold
    roles = parse_roles(a.roles, a.rounds)
    mas_llm, mod_llm = make_llms(a)
    out = Path(a.out) / time.strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    cfg = {"s": a.s, "rounds": a.rounds, "roles": roles, "lockstep": a.lockstep, "engine": a.engine,
           "contributors": a.contributors, "behavior_check": a.behavior_check, "label_fallback": not a.no_label_fallback,
           "sync_every": a.sync_every, "max_restarts": a.max_restarts, "github": a.github, "merge": not a.no_merge,
           "ci": not a.no_ci, "rebase": not a.no_rebase, "verify": not a.no_verify}
    if not task.tests_available():
        print(f"Note: cannot run {task.name}'s tests here ({', '.join(task.test_requires)} missing); test results show '-'.")
    seed_files = task.seed()
    config = {**vars(a), "task_path": task.path, "language": task.language, "roles": roles,
              "mas_llm": mas_llm.settings(), "modifier_llm": mod_llm.settings(), "server": server_info(mas_llm)}

    rows, meta = [], []
    for scenario in scenarios:
        for run in range(a.runs):
            for mode in modes:
                print(f"\n=== {task.name} | {a.engine} | {scenario} | {mode} | run {run}"
                      + (f" | {a.contributors} people" if a.contributors > 1 else ""))
                r, m = run_one(scenario, mode, run, cfg, mas_llm, mod_llm, task, seed_files)
                rows += r
                meta.append(m)
                (out / "results.json").write_text(json.dumps(
                    {"config": config, "mas_model": mas_llm.model, "rows": rows, "runs": meta,
                     "usage": {"mas": mas_llm.usage, "modifier": mod_llm.usage}}, indent=1, default=str))
    summarize(rows, meta)
    from analysis.plots import make_all
    print("\nGraphs:", ", ".join(make_all(out)))
    print("Saved to", out)


if __name__ == "__main__":
    main()
