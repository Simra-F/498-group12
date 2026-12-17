from ctxdrift.repository.repo import LocalRepo
from ctxdrift.repository.symbols import extract
from ctxdrift.repository.taskspec import load_task
from github_modifier.modifier import Modifier, Truth
from github_modifier.scenarios import LEVELS

JS = load_task("javascript")
SEED, TASK, FACTS, KEYWORDS, FOCUS = JS.seed(), JS.text, JS.facts, JS.keywords, list(JS.focus)


def world(level="heavy", seed=3, task=JS, llm=None):
    """A fresh repository, its ground truth and one person changing it."""
    files = task.seed()
    repo = LocalRepo(files)
    truth = Truth(extract(files), task.facts)
    level = LEVELS[level] if isinstance(level, str) else level
    return repo, truth, Modifier(repo, truth, level, task, llm, seed=seed)
