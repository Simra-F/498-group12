from ctxdrift.agents.llm import LLM
from ctxdrift.repository.repo import LocalRepo
from ctxdrift.run_experiment import run_tests
from ctxdrift.repository.symbols import extract
from ctxdrift.repository.taskspec import available, load_task
from github_modifier.modifier import Crowd, Modifier, Truth
from github_modifier.scenarios import LEVELS, Level

from common import FACTS, JS, SEED, world

ALL_OPS = ["rename", "cosmetic", "issue", "close_issue", "revert", "pr_open", "pr_merge", "pr_reject", "add_helper"]


def test_all_operations_in_every_language():
    """The truth matches the repository and the project still passes its tests."""
    ops_seen = set()
    for name in available():
        t = load_task(name)
        seed = t.seed()
        repo = LocalRepo(seed)
        truth = Truth(extract(seed), t.facts)
        verify = (lambda f, t=t: run_tests(f, t)[0]) if t.tests_available() else None
        m = Modifier(repo, truth, Level("all", 3.0, {op: 1 for op in ALL_OPS}, 40), t, seed=1, verify=verify)
        for _ in range(8):
            m.step()
        assert len(m.log) >= 15 and not any("error" in r for r in m.log), name
        assert set(truth.current.values()) <= set(extract(repo.files())), name
        assert len({r["author"] for r in m.log}) > 1
        ops_seen |= {r["op"] for r in m.log if not r.get("skipped")}
        assert run_tests(repo.files(), t)[0] in (True, None), name
        assert "(by " in repo.files()[t.status["file"]], name
    assert set(ALL_OPS) <= ops_seen, set(ALL_OPS) - ops_seen


def test_crowd_of_people():
    """Each person acts in lockstep, all share one Truth, and a crowd of one is the single modifier."""
    def log_of(make):
        repo = LocalRepo(SEED)
        truth = Truth(extract(SEED), FACTS)
        m = make(repo, truth)
        for _ in range(4):
            m.step()
        return m.log, repo, truth

    single, _, _ = log_of(lambda r, t: Modifier(r, t, LEVELS["heavy"], JS, seed=3))
    one, _, _ = log_of(lambda r, t: Crowd(1, r, t, LEVELS["heavy"], JS, seed=3))
    assert [x["summary"] for x in single] == [x["summary"] for x in one]
    three, repo, truth = log_of(lambda r, t: Crowd(3, r, t, LEVELS["heavy"], JS, seed=3))
    assert len(three) > len(one) and len({x["actor"] for x in three}) >= 2
    assert {x["actor"] for x in three} <= {"person 1", "person 2", "person 3"}
    assert set(truth.current.values()) <= set(extract(repo.files())) | {h.symbol for h in JS.helpers}


def test_behaviour_change_keeps_the_name():
    repo, truth, m = world(Level("b", 1.0, {"behavior": 1.0}, 3), seed=0, llm=LLM(backend="mock"))
    before = repo.files()["src/storage.js"]
    for _ in range(3):
        m.act()
    after = repo.files()["src/storage.js"]
    assert after != before and set(extract({"s.js": after})) == set(extract({"s.js": before}))
    assert all(w in after for w in ("archived", "trim()", "toISOString"))
    assert not m._open_behaviors()
    assert truth.snapshot()["stale"] == set()
