"""Run the modifier alone against a real GitHub repository.

  python3 -m github_modifier --task python --level heavy --minutes 5 --reset --model Qwen/Qwen2.5-7B-Instruct
"""
from __future__ import annotations
import argparse
import os
import time

from ctxdrift.agents.llm import BACKENDS, LLM
from ctxdrift.run_experiment import run_tests
from ctxdrift.repository.symbols import extract
from ctxdrift.repository.taskspec import available, load_task

from .github_repo import GitHubRepo
from .modifier import HopClock, Modifier, Truth
from .scenarios import LEVELS


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task", default="javascript", help=f"task name or YAML path ({', '.join(available())})")
    ap.add_argument("--repo", default=os.getenv("GITHUB_REPO"), help="OWNER/NAME (default: $GITHUB_REPO, else the task's repo)")
    ap.add_argument("--level", choices=list(LEVELS), default="moderate")
    ap.add_argument("--minutes", type=float, default=5)
    ap.add_argument("--interval", type=float, default=20, help="seconds that count as one 'stage' for the level's rate")
    ap.add_argument("--reset", action="store_true", help="restore the seed files on main first")
    ap.add_argument("--backend", choices=BACKENDS, default="vllm")
    ap.add_argument("--model", help="served model name; without it the modifier uses rule-based choices")
    ap.add_argument("--base-url", default="http://localhost:8000/v1")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)

    task = load_task(a.task)
    repo = GitHubRepo(a.repo or task.repo)
    if a.reset:
        repo.reset(task.seed(), task.display_name)
        print("Reset main to the seed state.")
    files = repo.files()
    level = LEVELS[a.level]
    level.max_events = 10_000
    verify = (lambda f: run_tests(f, task)[0]) if task.tests_available() else None
    m = Modifier(repo, Truth(extract(files), task.facts), level, task,
                 LLM(a.model, a.backend if (a.model or os.getenv("MODEL")) else "mock", a.base_url, max_tokens=300), a.seed, HopClock(a.interval), verify=verify)
    print(f"Modifying {repo.url} ({a.level}) for {a.minutes} min." + (f" Site: {repo.pages_url}" if task.language == "javascript" else ""))
    m.start()
    try:
        time.sleep(a.minutes * 60)
    except KeyboardInterrupt:
        pass
    m.stop()
    print(f"Done: {len(m.log)} changes.")


if __name__ == "__main__":
    main()
