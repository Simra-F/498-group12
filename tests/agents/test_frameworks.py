import pytest

from ctxdrift.agents.llm import LLM
from ctxdrift.agents.pipeline import run_chain
from ctxdrift.repository.repo import LocalRepo
from ctxdrift.agents.roles import default_roles
from ctxdrift.repository.symbols import extract
from ctxdrift.sync.handoff import FRAMEWORK_MODES
from github_modifier.modifier import Crowd, Truth
from github_modifier.scenarios import LEVELS

from common import FACTS, FOCUS, JS, KEYWORDS, SEED, TASK

pytest.importorskip("langgraph")
pytest.importorskip("langchain.agents")
from ctxdrift.agents.frameworks import run_framework_chain  # noqa: E402


@pytest.mark.parametrize("mode", FRAMEWORK_MODES)
def test_langgraph_and_langchain_score_exactly_like_the_manual_pipeline(mode):
    scores = {}
    for engine in ("manual", "langgraph", "langchain"):
        repo = LocalRepo(SEED)
        truth = Truth(extract(SEED), FACTS)
        crowd = Crowd(2, repo, truth, LEVELS["heavy"], JS, seed=3)
        llm = LLM(backend="mock")
        if engine == "manual":
            rows, _ = run_chain(llm, repo, TASK, truth, KEYWORDS, FOCUS, mode=mode, lockstep=crowd)
        else:
            rows, _ = run_framework_chain(engine, llm, repo, TASK, truth, KEYWORDS, FOCUS, mode=mode, lockstep=crowd)
            assert all(r["engine"] == engine for r in rows)
        assert [r["role"] for r in rows] == default_roles()
        scores[engine] = [round(r["info_loss"], 6) for r in rows]
    assert scores["langgraph"] == scores["manual"] == scores["langchain"], scores
