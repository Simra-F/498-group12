from ctxdrift.repository.repo import LocalRepo
from ctxdrift.scoring import evaluate
from ctxdrift.sync.source_of_truth import SourceOfTruth
from ctxdrift.repository.symbols import extract, rename
from ctxdrift.sync.handoff import fix_names, fixable
from github_modifier.modifier import Truth

from common import FACTS, FOCUS, JS, KEYWORDS, SEED, TASK


def test_rename_then_revert_nets_to_zero():
    repo = LocalRepo(SEED)
    v = SourceOfTruth(repo, KEYWORDS)
    repo.commit("rename", rename(repo.files(), "loadTasks", "fetchTasks"))
    changes = v.diff(0)
    assert [c.kind for c in changes] == ["rename"] and "fetchTasks" in changes[0].text
    repo.commit("revert", rename(repo.files(), "fetchTasks", "loadTasks"))
    assert v.diff(0) == []
    assert v.relevant(v.diff(1), "uses fetchTasks")


def test_issue_relevance_and_cosmetic_ignored():
    repo = LocalRepo(SEED)
    v = SourceOfTruth(repo, KEYWORDS)
    repo.commit("style", {"styles/main.css": SEED["styles/main.css"].replace("#2f6fde", "#be123c")})
    assert v.diff(0) == []
    n = repo.open_issue(JS.requirements[0].title, JS.requirements[0].body)
    assert len(v.relevant(v.diff(0), "")) == 1
    repo.close_issue(n)
    assert v.diff(0) == []
    v.reconcile()
    assert v.missed == 0


def test_pr_lifecycle():
    repo = LocalRepo(SEED)
    v = SourceOfTruth(repo, KEYWORDS)
    files = repo.files()
    n = repo.open_pr("refactor: rename loadTasks to readTasks", "Proposal.", rename(files, "loadTasks", "readTasks"))
    out = "const rows = readTasks();"
    d = v.divergence(out, 0, TASK)
    assert d and "open PR #" in d[0].text and d[0].names == ("readTasks", "loadTasks")
    assert fix_names(out, fixable(d)) == "const rows = loadTasks();"
    assert not v.relevant(v.diff(0), "planning the export")
    m = repo.open_pr("refactor: rename loadTasks to getTasks", f"Supersedes #{n}.", rename(files, "loadTasks", "getTasks"))
    repo.close_pr(n)
    told = v.relevant(v.diff(0), out)
    assert any(c.kind == "pr_superseded" and f"replaced by #{m}" in c.text for c in told)
    repo.close_pr(m)
    assert any(c.kind == "pr_rejected" for c in v.relevant(v.diff(0), "uses getTasks"))
    k = repo.open_pr("refactor: rename loadTasks to fetchTasks", "", rename(repo.files(), "loadTasks", "fetchTasks"))
    assert repo.merge_pr(k)
    assert not v.divergence("const rows = fetchTasks();", 0, TASK)
    v.reconcile()
    assert v.missed == 0


def test_brief_and_code_name_fix():
    repo = LocalRepo(SEED)
    v = SourceOfTruth(repo, KEYWORDS)
    repo.commit("r", rename(repo.files(), "loadTasks", "fetchTasks"))
    brief = v.brief(v.version, repo.files())
    assert "src/storage.js: STORAGE_KEY, addTask, fetchTasks" in brief and "RULES (CONTRIBUTING.md):" in brief
    out = "const rows = loadTasks();"
    assert fix_names(out, fixable(v.divergence(out, 0, TASK))) == "const rows = fetchTasks();"


def test_focus_relevance():
    repo = LocalRepo(SEED)
    v = SourceOfTruth(repo, KEYWORDS)
    repo.commit("r1", rename(repo.files(), "removeTask", "deleteTask"))
    repo.commit("r2", rename(repo.files(), "THEMES", "THEME_LIST"))
    assert [c.names[0] for c in v.relevant(v.diff(0), TASK, FOCUS)] == ["removeTask"]


def test_scoring_detects_stale_names_and_issue_overrides():
    truth = Truth(extract(SEED), FACTS)
    truth.rename("loadTasks", "fetchTasks")
    truth.requirements[1] = JS.requirements[0]
    snap = truth.snapshot()
    bad = evaluate("const rows = loadTasks(); BUTTONS.Export = x; // csv, node:test", snap)
    good = evaluate("const rows = fetchTasks(); BUTTONS.Export = x; // jsonl, node:test", snap)
    assert bad["stale_mentions"] == ["loadTasks"] and "export_format" in bad["failed_facts"]
    assert good["info_loss"] == 0
