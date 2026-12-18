import pytest

from ctxdrift.agents.llm import LLM
from ctxdrift.agents.pipeline import run_chain
from ctxdrift.agents.roles import default_roles, parse_roles, role_class
from ctxdrift.scoring import evaluate
from github_modifier.scenarios import Level

from common import FOCUS, KEYWORDS, TASK, world


def chain(mode, level="heavy", seed=3, **kw):
    repo, truth, m = world(level, seed)
    rows, final = run_chain(LLM(backend="mock"), repo, TASK, truth, KEYWORDS, FOCUS, mode=mode, lockstep=m, **kw)
    return rows, final, truth


def test_lean2_beats_no_sync_and_leaves_no_stale_names():
    none, _, _ = chain("none")
    lean2, final, truth = chain("lean2")
    assert [r["role"] for r in lean2] == default_roles()
    assert sum(r["info_loss"] for r in lean2) < sum(r["info_loss"] for r in none)
    assert not evaluate(final, truth.snapshot())["stale_mentions"]


def test_raw_score_is_kept_before_names_are_fixed():
    rows, _, _ = chain("lean2")
    for r in rows:
        assert r["raw_stale_rate"] >= r["stale_rate"]
        assert set(r["stale_mentions"]) <= set(r["raw_stale_mentions"])
    if any(r["code_fixes"] for r in rows):
        assert any(r["raw_stale_mentions"] for r in rows)
    none, _, _ = chain("none")
    assert all(r["raw_info_loss"] == r["info_loss"] for r in none)


def test_aware_keeps_a_ledger_of_earlier_stages():
    rows, final, _ = chain("aware")
    assert final and [r["role"] for r in rows] == default_roles()
    assert any(r.get("ledger_items") for r in rows[1:])


@pytest.mark.parametrize("mode", ["aware@300", "cut@300"])
def test_stress_variants_run_as_aware(mode):
    from ctxdrift.sync.handoff import ledger_variant
    name, budget, cut = ledger_variant(mode)
    rows, _, _ = chain(name, ledger_budget=budget, ledger_cut=cut, rounds=4)
    assert len(rows) == len(default_roles(4))


def test_s_bounds_how_many_changes_an_agent_may_miss():
    one_issue = Level("one", 20.0, {"issue": 1}, 1)
    eager, _, _ = chain("lean2", one_issue, seed=0, rounds=1)
    lazy, _, _ = chain("lean2", one_issue, seed=0, rounds=1, s=5)
    assert any(r["refreshed"] for r in eager) and not any(r["refreshed"] for r in lazy)


def test_roles_classes_and_long_pipeline():
    assert parse_roles("default") == default_roles() and len(parse_roles("long")) == 10
    custom = parse_roles("planner,data_engineer:implement,qa_tester,lead")
    assert [role_class(r) for r in custom] == ["plan", "implement", "verify", "integrate"]
    rows, _, _ = chain("lean2", seed=2, roles=parse_roles("long"))
    assert [r["role"] for r in rows] == parse_roles("long") and rows[1]["role_class"] == "plan"
    by_class = {r["role_class"]: r["prompt_tokens"] for r in rows}
    assert by_class["plan"] < by_class["implement"]


def test_baselines_restart_interval_commit():
    for mode in ("restart", "interval", "commit"):
        rows, final, _ = chain(mode, seed=1, max_restarts=2, sync_every=2)
        assert final and rows[-1]["role"] == "lead", mode
        if mode == "restart":
            n = sum(r["trigger"] == "restart" for r in rows)
            assert 1 <= n == rows[-1]["restarts"] <= 2 and len(rows) > 7
        else:
            assert mode in {r["trigger"] for r in rows}, mode
            assert any(r["update_tokens"] for r in rows), mode
