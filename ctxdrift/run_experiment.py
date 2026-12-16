"""Run the MAS (Agent 1) on Feature A while one or more people (the modifier, Agent 2) change the same repository
in parallel, for every scenario x mode x run. The core question: can a multi-agent system building ONE feature keep
up with a repository that other people keep changing?

At the end the MAS's pull request gets one CI round and is auto-merged into main (three-way merge against everything
contributors pushed meanwhile). If main moved under it and the merge conflicts, the lead gets one rebase round: it
sees the files as they are on main NOW and re-applies the feature, like a contributor rebasing (--no-rebase turns
this off). The repository's tests are then run on the result.

  python -m ctxdrift.run_experiment --task python --mas-model qwen2.5:7b --runs 3      # in-memory repo, Ollama
  python -m ctxdrift.run_experiment --backend vllm --mas-model Qwen/Qwen2.5-7B-Instruct # vLLM server
  python -m ctxdrift.run_experiment --engine langgraph --modes none,full,hybrid,lean2  # LangGraph default MAS
  python -m ctxdrift.run_experiment --contributors 3                                   # three people at once
  python -m ctxdrift.run_experiment --task java --github --watch --mas-model qwen2.5:7b  # live on GitHub
  python -m ctxdrift.run_experiment --backend sim --runs 30 --lockstep                 # rough prediction, no GPU
  python -m ctxdrift.run_experiment --backend mock                                     # offline smoke run

Tasks (one sandbox repository per language) are in tasks/: javascript (default), python, java, cpp.
"""
from __future__ import annotations
import argparse
import importlib.util
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from github_modifier.modifier import Crowd, HopClock, Truth
from github_modifier.scenarios import LEVELS
from kv_efficiency.server import metrics_change, read_metrics, reset_cache, server_info, summary

from .frameworks import ENGINES, FRAMEWORK_MODES, require_frameworks, run_framework_chain
from .llm import BACKENDS, LLM
from .pipeline import MODES, parse_files, run_chain
from .repo import LocalRepo
from .roles import parse_roles
from .symbols import TEST_PATH, extract, mentions
from .taskspec import Task, available, load_task
from .watch import Watcher

FAIL_WORDS = ("not ok", "Error", "error:", "expected", "actual", "FAILED", "failed", "AssertionError", "Exception", "assert ")


def run_tests(files: dict, task: Task):
    """(True/False, failure lines) for the task's test command run on these files in a temporary directory;
    (None, reason) if this machine cannot run them (e.g. no JDK for the Java sandbox)."""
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


def run_node_tests(files: dict):
    """True/False = the JavaScript sandbox's `node --test` passed/failed; None = node not installed."""
    return run_tests(files, load_task("javascript"))[0]


def ci_problems(current: dict, changes: dict, task: Task = None) -> list:
    """What a CI check would flag on the MAS's pull request: deleted symbols, rewritten tests, failing tests."""
    task = task or load_task("javascript")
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
    """One CI round, as on a real project: the lead sees the failures and fixes its pull request."""
    prompt = (f"### TASK\n{task.text}\n\n### CI FAILED ON YOUR PULL REQUEST\n" + "\n".join(f"- {x}" for x in problems)
              + "\n\n### THOSE FILES ON MAIN NOW\n" + _files_block({p: current[p] for p in changes if p in current})
              + "\n\n### YOUR PULL REQUEST\n" + _files_block(changes)
              + "\n\n### YOUR ROLE\nLEAD. Fix the pull request so CI passes. Output every changed file COMPLETE, "
                "each preceded by its path on its own line and followed by a fenced code block.")
    text, _ = llm.chat(task.system_prompt, prompt, agent="lead-ci")
    return {**changes, **parse_files(text, current)}


REBASE_PROBLEM = ("Other contributors merged changes to main while you worked, and your pull request now conflicts "
                  "with them ({files}). Start from each file AS IT IS ON MAIN NOW (shown below), re-apply the feature "
                  "on top of it, keep every existing function and use the names that exist on main now.")


def merge_with_rebase(llm, repo, pr, changes, task, title, rebase=True) -> tuple:
    """Merge the MAS's PR. If main moved under it and the merge conflicts, the lead gets ONE rebase round on the
    current main (the realistic answer to "people kept changing the repo"), then the rebased PR is merged.
    Returns (merged, changes, pr, info)."""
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
    merged = repo.merge_pr(pr)
    return merged, changes, pr, {"first_try": False, "rebased": True, "main": now}


GRAPHS = Path(__file__).resolve().parent.parent / "statistics" / "graphs" / "plots.py"


def load_plots():
    """The graph module, statistics/graphs/plots.py. It is loaded by path because a package named `statistics` would
    hide Python's own statistics module, so that folder deliberately has no __init__.py."""
    if "ctxdrift_plots" not in sys.modules:
        spec = importlib.util.spec_from_file_location("ctxdrift_plots", GRAPHS)
        module = importlib.util.module_from_spec(spec)
        sys.modules["ctxdrift_plots"] = module
        spec.loader.exec_module(module)
    return sys.modules["ctxdrift_plots"]


def parse_s(value: str) -> float:
    return float("inf") if value.lower() in ("inf", "none", "off") else float(value)


def run_one(scenario, mode, run, cfg, mas_llm, mod_llm, task=None, seed_files=None):
    """cfg keys: s, t_max, rounds, roles, lockstep, lookup, github, merge, ci, verify, watch, out, sync_every,
    max_restarts."""
    task = task if isinstance(task, Task) else load_task(task or "javascript")
    seed_files = seed_files or task.seed()
    if cfg.get("github"):
        from github_modifier.github_repo import GitHubRepo
        repo = GitHubRepo(cfg["github"])
        repo.reset(seed_files, task.display_name)
        if cfg.get("watch"):
            repo.start_watch()
    else:
        repo = LocalRepo(seed_files)
    truth = Truth(extract(seed_files), task.facts)
    clock = HopClock(0.05 if mas_llm.backend in ("mock", "sim") else 20.0)
    mas_llm.sim_seed = f"{scenario}-{run}"
    verify = None
    if cfg.get("verify", mas_llm.backend not in ("mock", "sim")) and task.tests_available():
        verify = lambda files: run_tests(files, task)[0]
    # one or more people changing the repository while the MAS works (a crowd of one = the original modifier)
    modifier = Crowd(cfg.get("contributors", 1), repo, truth, LEVELS[scenario], task, mod_llm, seed=run, clock=clock,
                     verify=verify)
    engine = cfg.get("engine", "manual")
    watcher = (Watcher(repo, task, scenario, mode, run, cfg.get("out"), github=bool(cfg.get("github")))
               if cfg.get("watch") and engine == "manual" else None)
    base = repo.checkpoint()                      # what the MAS's PR is written against
    if not cfg.get("keep_cache"):                 # kv_efficiency/concurrency.py clears the cache itself
        reset_cache(mas_llm)                      # each chain starts with an empty cache (vLLM only)
    metrics_before = read_metrics(mas_llm)
    if not cfg.get("lockstep"):
        modifier.start()
    try:
        common = dict(mode=mode, s=cfg.get("s", 0), t_max=cfg.get("t_max"), rounds=cfg.get("rounds", 2), clock=clock,
                      lockstep=modifier if cfg.get("lockstep") else None, roles=cfg.get("roles"),
                      system=task.system_prompt, rules_file=task.rules_file,
                      poll=bool(cfg.get("github") and cfg.get("watch")), drift_threshold=cfg.get("drift_threshold", 0),
                      behavior_check=cfg.get("behavior_check", False), label_fallback=cfg.get("label_fallback", True))
        if engine == "manual":
            rows, final = run_chain(mas_llm, repo, task.text, truth, task.keywords, task.focus,
                                    lookup=cfg.get("lookup", True), observer=watcher,
                                    sync_every=cfg.get("sync_every", 2), max_restarts=cfg.get("max_restarts", 2), **common)
        else:
            rows, final = run_framework_chain(engine, mas_llm, repo, task.text, truth, task.keywords, task.focus,
                                              **common)
    finally:
        modifier.stop()
    server_metrics = metrics_change(metrics_before, read_metrics(mas_llm))   # we record metrics for this experiment

    # The MAS's pull request: auto-merged into main like any other contributor's
    feature = {"files": [], "merged": None, "merged_first_try": None, "rebased": False, "tests_pass": None,
               "stale_in_feature": [], "source": None, "dropped_symbols": []}
    current = repo.files()
    changes = parse_files(final, current)
    feature["source"] = "lead" if changes else None
    if not changes:                               # the lead only summarized: ship the team's latest files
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
            current = info.get("main", current)    # a rebased PR is compared with the main it was rebased on
        feature["pr"] = pr
        # describe the PR that was finally proposed (after a rebase, the rebased one)
        feature["files"] = sorted(changes)
        before = extract({p: current[p] for p in changes if p in current})
        feature["dropped_symbols"] = sorted(set(before) - set(extract(changes)))
        feature["rewrote_tests"] = sorted(p for p in changes if TEST_PATH.search(p) and p in current)
        stale = truth.snapshot()["stale"]
        feature["stale_in_feature"] = sorted(n for n in stale if mentions(n, "\n".join(changes.values())))
        if watcher:
            watcher.pull_request(pr, feature["merged"], feature["tests_pass"], feature.get("ci"))
    elif watcher:
        watcher.no_pull_request()
    people = cfg.get("contributors", 1)
    for r in rows:
        r.update(scenario=scenario, mode=mode, run=run, task=task.name, engine=engine, contributors=people)
    return rows, {"scenario": scenario, "mode": mode, "run": run, "task": task.name, "engine": engine,
                  "contributors": people, "modifier_log": modifier.log,
                  "repo_events": len(repo.events), "feature": feature, "final_text": final,
                  "context_overflows": mas_llm.overflows, "server_metrics": server_metrics}


def summarize(rows, meta):
    cached = any(r.get("cached_tokens") is not None for r in rows)
    print(f"\n{'scenario':<10}{'mode':<8}{'retained':>9}{'final':>7}{'staleness':>10}{'refreshes':>10}"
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
        print(f"{sc:<10}{mode:<8}{statistics.mean(1 - r['info_loss'] for r in rs):>9.2f}"
              f"{statistics.mean(1 - r['info_loss'] for r in rs if r['hop'] == last):>7.2f}"
              f"{statistics.mean(r['unseen_relevant'] for r in rs):>10.2f}"
              f"{sum(r['refreshed'] for r in rs) / n_runs:>10.1f}"
              f"{sum(r['prompt_tokens'] for r in rs) / n_runs:>11.0f}{sum(r['recomputed_tokens'] for r in rs) / n_runs:>11.0f}"
              f"{hit}{pct('merged_first_try'):>10}{pct('merged'):>8}{pct('tests_pass'):>9}")
    print("  1st merge = the PR merged onto the moving main without a rebase; merged = after at most one rebase")
    # Numbers measured by vLLM itself (only shown when /metrics could be read)
    if any(m.get("server_metrics") for m in meta):
        print(f"\n{'scenario':<10}{'mode':<8}{'TTFT (s)':>10}{'server hit':>11}")
        for sc, mode in dict.fromkeys((m["scenario"], m["mode"]) for m in meta):
            ttft, hit_rate = summary([m.get("server_metrics", {}) for m in meta if m["scenario"] == sc and m["mode"] == mode])
            ttft_text = f"{ttft:.3f}" if ttft is not None else "-"
            hit_text = f"{100 * hit_rate:.0f}%" if hit_rate is not None else "-"
            print(f"{sc:<10}{mode:<8}{ttft_text:>10}{hit_text:>11}")
    over = sum(m.get("context_overflows", 0) for m in meta)
    if over:
        print(f"\nWarning: {over} prompts probably exceeded --num-ctx (Ollama truncates them). Raise --num-ctx and rerun.")


def add_model_args(ap):
    g = ap.add_argument_group("models (open-weight only; nothing is chosen for you)")
    g.add_argument("--backend", choices=BACKENDS, help="for both agents (default: $LLM_BACKEND or ollama)")
    g.add_argument("--base-url", help="server URL for the MAS (default per backend, e.g. http://localhost:11434)")
    g.add_argument("--mas-model", default=None, help="e.g. qwen2.5:7b, qwen2.5:14b, qwen3:8b, llama3.1:8b, gemma3:12b ($MODEL)")
    g.add_argument("--modifier-backend", choices=BACKENDS, help="backend for the modifier (default: same as --backend)")
    g.add_argument("--modifier-base-url", help="server URL for the modifier (default: same as the MAS)")
    g.add_argument("--modifier-model", default=None, help="default: same as --mas-model")
    g.add_argument("--num-ctx", type=int, default=None, help="Ollama context window in tokens (default $NUM_CTX or 16384)")
    g.add_argument("--max-tokens", type=int, default=1500, help="max output tokens per MAS call")
    g.add_argument("--temperature", type=float, default=0.2)
    g.add_argument("--sim-preset", choices=["small", "medium", "large"], default=None)


def make_llms(a):
    if a.sim_preset:
        os.environ["SIM_PRESET"] = a.sim_preset
    mas = LLM(a.mas_model, a.backend, a.base_url, max_tokens=a.max_tokens, num_ctx=a.num_ctx, temperature=a.temperature)
    mod_backend = a.modifier_backend or a.backend
    mod_url = a.modifier_base_url or (a.base_url if mod_backend == a.backend else None)
    mod = LLM(a.modifier_model or a.mas_model, mod_backend, mod_url, max_tokens=300, num_ctx=a.num_ctx,
              temperature=a.temperature)
    return mas, mod


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task", default="javascript", help=f"task name or YAML path ({', '.join(available())})")
    ap.add_argument("--scenarios", default="static,light,moderate,heavy,churn", help=f"from: {', '.join(LEVELS)}")
    ap.add_argument("--modes", default=None,
                    help="default: none,full,v,lean (manual) or none,full,hybrid,lean2 (frameworks); also: drift, hybrid, lean2, aware, restart, interval, commit")
    ap.add_argument("--sync-every", type=int, default=2, help="interval mode: deliver V's updates every k stages")
    ap.add_argument("--max-restarts", type=int, default=2, help="restart mode: at most this many full restarts per run")
    ap.add_argument("--roles", default="default", help="default | short | long | comma list (name or name:class)")
    ap.add_argument("--drift-threshold", type=int, default=0, help="drift mode: re-run a stage when its output contradicts more than this many V facts")
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--s", type=parse_s, default=0.0, help="count bound: refresh when relevant unseen changes > s ('inf' = off)")
    ap.add_argument("--t-max", type=float, default=1.0, help="time bound in agent calls a relevant change may wait (-1 = off)")
    ap.add_argument("--rounds", type=int, default=2, help="coder/reviewer rounds of the default pipeline")
    ap.add_argument("--lockstep", action="store_true", help="modifier acts between stages (reproducible) instead of in parallel")
    ap.add_argument("--no-lookup", action="store_true", help="V mode without the lookup tool")
    ap.add_argument("--engine", choices=ENGINES, default="manual",
                    help="who orchestrates the MAS: manual (pipeline.run_chain), langgraph or langchain (framework "
                         f"defaults; modes {', '.join(FRAMEWORK_MODES)})")
    ap.add_argument("--contributors", type=int, default=1,
                    help="people changing the repository at the same time, each at the scenario's rate (default 1)")
    ap.add_argument("--no-rebase", action="store_true",
                    help="no rebase round when the MAS's PR conflicts with main (reproduces older results)")
    ap.add_argument("--behavior-check", action="store_true",
                    help="mode aware: when a symbol the earlier stages relied on keeps its name but its code changes, "
                         "ask the model (one short call per symbol) whether those stages relied on the old behaviour")
    ap.add_argument("--no-label-fallback", action="store_true",
                    help="mode aware: never ask the model to label unsure ledger items (pure code)")
    ap.add_argument("--no-merge", action="store_true", help="open the MAS's PR but do not auto-merge it")
    ap.add_argument("--no-ci", action="store_true", help="skip the CI round (tests + deleted-symbol check, one fix-up by the lead)")
    ap.add_argument("--no-verify", action="store_true", help="let contributor commits land even if they break the tests")
    ap.add_argument("--github", nargs="?", const="", default=None,
                    help="run against the real GitHub sandbox: OWNER/NAME, or bare --github for the task's `repo`")
    ap.add_argument("--watch", action="store_true",
                    help="live watch: one line per subagent, a Markdown transcript per run, and on GitHub a tracking issue")
    ap.add_argument("--out", default="runs")
    add_model_args(ap)
    a = ap.parse_args(argv)

    task = load_task(a.task)
    if a.github == "":
        a.github = os.getenv("GITHUB_REPO") or task.repo
        if not a.github:
            ap.error(f"{task.path} has no `repo`; pass --github OWNER/NAME")
    if a.modes is None:
        a.modes = "none,full,v,lean" if a.engine == "manual" else ",".join(FRAMEWORK_MODES)
    modes = [m.strip() for m in a.modes.split(",") if m.strip()]
    allowed = MODES if a.engine == "manual" else FRAMEWORK_MODES
    bad = [m for m in modes if m not in allowed]
    if bad:
        ap.error(f"mode(s) {bad} not available for --engine {a.engine}; choose from {', '.join(allowed)}")
    if a.engine != "manual":
        require_frameworks(a.engine)
    if a.contributors < 1:
        ap.error("--contributors must be at least 1")
    scenarios = [x.strip() for x in a.scenarios.split(",") if x.strip()]
    if [x for x in scenarios if x not in LEVELS]:
        ap.error(f"unknown scenario; choose from {', '.join(LEVELS)}")
    roles = parse_roles(a.roles, a.rounds)
    mas_llm, mod_llm = make_llms(a)
    out = Path(a.out) / time.strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    cfg = {"s": a.s, "t_max": None if a.t_max < 0 else a.t_max, "rounds": a.rounds, "roles": roles, "lockstep": a.lockstep,
           "lookup": not a.no_lookup, "github": a.github, "merge": not a.no_merge, "ci": not a.no_ci,
           "verify": not a.no_verify, "drift_threshold": a.drift_threshold, "watch": a.watch, "out": str(out),
           "sync_every": a.sync_every, "max_restarts": a.max_restarts,
           "engine": a.engine, "contributors": a.contributors, "rebase": not a.no_rebase,
           "behavior_check": a.behavior_check, "label_fallback": not a.no_label_fallback}
    if not task.tests_available():
        print(f"Note: cannot run {task.name}'s tests here ({', '.join(task.test_requires)} missing): contributor changes are "
              f"not test-checked and PR test results will show '-'.")
    seed_files = task.seed()
    config = {**vars(a), "task_path": task.path, "language": task.language, "roles": roles,
              "mas_llm": mas_llm.settings(), "modifier_llm": mod_llm.settings(),
              "server": server_info(mas_llm)}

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
    print("\nGraphs:", ", ".join(load_plots().make_all(out)))
    print("Saved to", out)


if __name__ == "__main__":
    main()
