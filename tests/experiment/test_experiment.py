import os
import shutil

from ctxdrift.agents.llm import LLM, cached_tokens
from ctxdrift.repository.repo import LocalRepo
from ctxdrift.run_experiment import ci_problems, main, merge_with_rebase, run_one

from common import JS, SEED


def reply(text):
    return text, {"prompt_tokens": 1, "completion_tokens": 1, "seconds": 0.0}


def test_ci_check_finds_broken_names():
    bad = {"src/components/toolbar.js": "const BUTTONS = {};\n", "tests/export.test.js": 'test("x", () => {});\n'}
    problems = ci_problems(SEED, bad, JS)
    assert any("handleAdd" in p for p in problems)
    if shutil.which("node"):
        assert any("node --test fails" in p for p in problems)


def test_feature_pr_is_merged():
    llm = LLM(backend="mock")
    lead = "src/components/toolbar.js\n```js\n" + SEED["src/components/toolbar.js"].replace(
        '"Theme": nextTheme', '"Theme": nextTheme, "Export": () => loadTasks()') + "```"
    llm.chat = lambda system, user, agent="", **k: reply(lead if agent == "lead" else "ok")
    _, meta = run_one("static", "none", 0, {"lockstep": True}, llm, llm, JS)
    assert meta["feature"]["merged"] is True and meta["feature"]["tests_pass"] in (True, None)


def test_conflicting_pr_is_rebased_onto_the_moving_main():
    repo = LocalRepo(SEED)
    base = repo.checkpoint()
    mine = {"src/storage.js": SEED["src/storage.js"].replace("function loadTasks", "// export uses this\nfunction loadTasks")}
    repo.commit("someone else", {"src/storage.js": SEED["src/storage.js"].replace("function loadTasks", "// theirs\nfunction loadTasks")})
    llm, seen = LLM(backend="mock"), {}

    def lead(system, user, agent="", **k):
        seen["prompt"] = user
        rebased = repo.files()["src/storage.js"].replace("// theirs\n", "// theirs\n// export uses this\n")
        return reply(f"src/storage.js\n```js\n{rebased}```")
    llm.chat = lead
    pr = repo.open_pr("feature", "", mine, author="taskbox-mas", base=base)
    merged, _, _, info = merge_with_rebase(llm, repo, pr, mine, JS, "feature")
    assert merged and info == {"first_try": False, "rebased": True, "main": info["main"]}
    assert "AS IT IS ON MAIN NOW" in seen["prompt"]
    text = repo.files()["src/storage.js"]
    assert "// theirs" in text and "// export uses this" in text
    repo2 = LocalRepo(SEED)
    pr = repo2.open_pr("feature", "", mine, author="taskbox-mas", base=repo2.checkpoint())
    assert merge_with_rebase(llm, repo2, pr, mine, JS, "feature")[3] == {"first_try": True, "rebased": False}


def test_multi_user_run(tmp_path):
    main(["--backend", "mock", "--runs", "1", "--scenarios", "heavy", "--modes", "lean2,aware", "--contributors", "3",
          "--lockstep", "--no-ci", "--out", str(tmp_path)])
    out = next(tmp_path.iterdir())
    assert (out / "results.json").exists()


def test_full_experiment_writes_results_and_graphs(tmp_path):
    main(["--backend", "mock", "--runs", "1", "--scenarios", "static,heavy", "--out", str(tmp_path)])
    out = next(tmp_path.iterdir())
    assert (out / "results.json").exists() and any(p.suffix == ".png" for p in out.iterdir())
    main(["--task", "cpp", "--backend", "mock", "--runs", "1", "--scenarios", "churn", "--modes", "none,lean2",
          "--roles", "short", "--out", str(tmp_path / "cpp")])
    assert next((tmp_path / "cpp").iterdir()).joinpath("results.json").exists()


def test_llm_settings_and_cache_measurement():
    old = os.environ.pop("MODEL", None)
    try:
        try:
            LLM(backend="vllm")
            raise AssertionError("a real backend must not pick a model silently")
        except SystemExit:
            pass
    finally:
        if old is not None:
            os.environ["MODEL"] = old
    assert LLM("Qwen/Qwen2.5-7B-Instruct", "vllm").settings()["base_url"].endswith(":8000/v1")
    assert cached_tokens({"usage": {"prompt_tokens": 900, "prompt_tokens_details": {"cached_tokens": 640}}}) == 640
    assert cached_tokens({"usage": {"prompt_tokens": 10}}) is None
