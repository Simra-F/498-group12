"""Offline tests (mock LLM, in-memory repo). Run: python -m pytest -q   (or: python tests/test_smoke.py)
Language toolchains that are missing (node, pytest, javac, c++) only skip the checks that need them."""
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ctxdrift.llm import LLM, cached_tokens  # noqa: E402
from ctxdrift.pipeline import _fix_names, parse_files, run_chain, stages  # noqa: E402
from ctxdrift.repo import LocalRepo, three_way  # noqa: E402
from ctxdrift.roles import parse_roles, role_class  # noqa: E402
from ctxdrift.frameworks import FRAMEWORK_MODES, run_framework_chain  # noqa: E402
from ctxdrift.run_experiment import ci_problems, main, merge_with_rebase, run_one, run_tests  # noqa: E402
from ctxdrift.source_of_truth import SourceOfTruth  # noqa: E402
from ctxdrift.symbols import extract, rename, renameable  # noqa: E402
from ctxdrift.taskspec import available, load_task  # noqa: E402
from ctxdrift.tracker import evaluate  # noqa: E402
from github_modifier.modifier import Crowd, Modifier, Truth  # noqa: E402
from github_modifier.scenarios import LEVELS, Level  # noqa: E402

JS = load_task("javascript")
SEED, TASK, FACTS, KEYWORDS, FOCUS_FILES = JS.seed(), JS.text, JS.facts, JS.keywords, JS.focus
REQUIREMENTS, HELPERS = JS.requirements, JS.helpers
ALL_OPS = ["rename", "cosmetic", "issue", "close_issue", "revert", "pr_open", "pr_merge", "pr_reject", "pr_supersede", "add_helper"]


def test_task_files_and_seed_symbols():
    assert set(available()) >= {"javascript", "python", "java", "cpp"}
    assert {"loadTasks", "BUTTONS", "STORAGE_KEY", "renderTasks"} <= set(extract(SEED))
    expect = {"python": {"load_tasks", "COMMANDS", "STORAGE_PATH"}, "java": {"loadTasks", "COMMANDS", "Storage"},
              "cpp": {"loadTasks", "COMMANDS", "STORAGE_PATH", "Task"}}
    for name, names in expect.items():
        t = load_task(name)
        assert names <= set(extract(t.seed())), name
        assert "Storage" not in renameable(t.seed()) and "main" not in renameable(t.seed())   # types/entry points stay
        assert len(t.facts) == 5 and len(t.requirements) == 3 and t.rules_file == "CONTRIBUTING.md"
        assert t.display_name in t.system_prompt


def test_every_seed_passes_its_own_tests():
    for name in available():
        t = load_task(name)
        ok, why = run_tests(t.seed(), t)
        assert ok in (True, None), f"{name}: {why}"          # None = toolchain not installed here


def test_v_rename_then_revert_nets_to_zero():
    repo = LocalRepo(SEED)
    v = SourceOfTruth(repo, KEYWORDS)
    repo.commit("rename", rename(repo.files(), "loadTasks", "fetchTasks"))
    changes = v.diff(0)
    assert [c.kind for c in changes] == ["rename"] and "fetchTasks" in changes[0].text
    assert v.lookup("loadTasks").startswith("`loadTasks` no longer exists")
    repo.commit("revert", rename(repo.files(), "fetchTasks", "loadTasks"))
    assert v.diff(0) == []                                  # net change is nothing
    assert v.relevant(v.diff(1), "uses fetchTasks")          # but an agent synced at v1 is stale


def test_v_issue_relevance_and_cosmetic_ignored():
    repo = LocalRepo(SEED)
    v = SourceOfTruth(repo, KEYWORDS)
    repo.commit("style", {"styles/main.css": SEED["styles/main.css"].replace("#2f6fde", "#be123c")})
    assert v.diff(0) == []                                  # cosmetic change: no fact changed
    n = repo.open_issue(REQUIREMENTS[0].title, REQUIREMENTS[0].body)
    assert len(v.relevant(v.diff(0), "")) == 1
    repo.close_issue(n)
    assert v.diff(0) == []                                  # opened and withdrawn: nothing to tell
    v.reconcile()
    assert v.missed == 0


def test_pr_lifecycle_in_v():
    repo = LocalRepo(SEED)
    v = SourceOfTruth(repo, KEYWORDS)
    files = repo.files()
    n = repo.open_pr("refactor: rename loadTasks to readTasks", "Proposal.", rename(files, "loadTasks", "readTasks"))
    out = "const rows = readTasks();"
    d = v.divergence(out, 0, TASK)
    assert d and "open PR #" in d[0].text and d[0].names == ("readTasks", "loadTasks")
    assert _fix_names(out, d) == "const rows = loadTasks();"                    # fixed to the name on main
    assert not v.relevant(v.diff(0), "planning the export")                       # proposals are not delivered
    m = repo.open_pr("refactor: rename loadTasks to getTasks", f"Supersedes #{n}.", rename(files, "loadTasks", "getTasks"))
    repo.close_pr(n)
    told = v.relevant(v.diff(0), out)                                              # the agent used readTasks
    assert any(c.kind == "pr_superseded" and f"replaced by #{m}" in c.text for c in told)
    assert "superseded by" in v.lookup(f"#{n}") and "not on main" in v.lookup("readTasks")
    repo.close_pr(m)
    assert any(c.kind == "pr_rejected" for c in v.relevant(v.diff(0), "uses getTasks"))
    k = repo.open_pr("refactor: rename loadTasks to fetchTasks", "", rename(repo.files(), "loadTasks", "fetchTasks"))
    assert repo.merge_pr(k)
    assert not v.divergence("const rows = fetchTasks();", 0, TASK)                # merged: the name is real now
    v.reconcile()
    assert v.missed == 0


def test_tracker_detects_stale_names_and_issue_overrides():
    truth = Truth(extract(SEED), FACTS)
    truth.rename("loadTasks", "fetchTasks")
    truth.requirements[1] = REQUIREMENTS[0]                 # JSONL replaces CSV
    snap = truth.snapshot()
    bad = evaluate("const rows = loadTasks(); BUTTONS.Export = x; // csv, node:test", snap)
    good = evaluate("const rows = fetchTasks(); BUTTONS.Export = x; // jsonl, node:test", snap)
    assert bad["stale_mentions"] == ["loadTasks"] and "export_format" in bad["failed_facts"]
    assert good["info_loss"] == 0


def test_modifier_all_ops_in_every_language():
    """Every operation on every sandbox: the truth matches the repo and the project still passes its tests."""
    ops_seen = set()
    for name in available():
        t = load_task(name)
        seed = t.seed()
        repo = LocalRepo(seed)
        truth = Truth(extract(seed), t.facts)
        level = Level("all", 3.0, {op: 1 for op in ALL_OPS}, 40)
        verify = (lambda f, t=t: run_tests(f, t)[0]) if t.tests_available() else None
        m = Modifier(repo, truth, level, t, seed=1, verify=verify)
        for _ in range(8):
            m.step()
        assert len(m.log) >= 15 and not any("error" in r for r in m.log), (name, [r for r in m.log if "error" in r])
        assert set(truth.current.values()) <= set(extract(repo.files())), name     # truth matches the repo
        assert len({r["author"] for r in m.log}) > 1
        ops_seen |= {r["op"] for r in m.log if not r.get("skipped")}
        assert run_tests(repo.files(), t)[0] in (True, None), name                # contributors kept CI green
        status = repo.files()[t.status["file"]]
        assert "(by " in status, name                                              # the status line shows changes
    assert set(ALL_OPS) <= ops_seen, set(ALL_OPS) - ops_seen


def test_v_beats_no_sync_on_heavy_changes():
    llm = LLM(backend="mock")
    result = {}
    for mode in ("none", "v"):
        repo = LocalRepo(SEED)
        truth = Truth(extract(SEED), FACTS)
        m = Modifier(repo, truth, LEVELS["heavy"], JS, seed=3)
        rows, _ = run_chain(llm, repo, TASK, truth, KEYWORDS, FOCUS_FILES, mode=mode, lockstep=m)
        assert [r["role"] for r in rows] == stages()
        result[mode] = sum(r["info_loss"] for r in rows)
    assert result["v"] < result["none"]


def test_lean_briefs_and_code_fixes():
    repo = LocalRepo(SEED)
    v = SourceOfTruth(repo, KEYWORDS)
    repo.commit("r", rename(repo.files(), "loadTasks", "fetchTasks"))
    brief = v.brief(v.version, repo.files())
    assert "src/storage.js: STORAGE_KEY, addTask, fetchTasks" in brief and "RULES (CONTRIBUTING.md):" in brief
    out = "const rows = loadTasks();"
    assert _fix_names(out, v.divergence(out, 0, TASK)) == "const rows = fetchTasks();"   # fixed by code, 0 tokens
    llm = LLM(backend="mock")
    tokens = {}
    for mode in ("none", "lean"):
        repo = LocalRepo(SEED)
        truth = Truth(extract(SEED), FACTS)
        m = Modifier(repo, truth, LEVELS["heavy"], JS, seed=3)
        rows, final = run_chain(llm, repo, TASK, truth, KEYWORDS, FOCUS_FILES, mode=mode, lockstep=m)
        tokens[mode] = sum(r["prompt_tokens"] for r in rows)
        if mode == "lean":
            assert not evaluate(final, truth.snapshot())["stale_mentions"]   # the PR text has no stale names
    assert tokens["lean"] < 0.8 * tokens["none"]


def test_lean2_and_ci_check():
    repo = LocalRepo(SEED)
    truth = Truth(extract(SEED), FACTS)
    m = Modifier(repo, truth, LEVELS["heavy"], JS, seed=3)
    rows, _ = run_chain(LLM(backend="mock"), repo, TASK, truth, KEYWORDS, FOCUS_FILES, mode="lean2", lockstep=m)
    assert len(rows) == 7
    bad = {"src/components/toolbar.js": 'const BUTTONS = {};\n', "tests/export.test.js": 'test("x", () => {});\n'}
    problems = ci_problems(SEED, bad, JS)
    assert any("handleAdd" in p for p in problems)
    if shutil.which("node"):
        assert any("node --test fails" in p for p in problems)


def test_roles_classes_and_long_pipeline():
    assert parse_roles("default") == stages() and len(parse_roles("long")) == 10
    custom = parse_roles("planner,data_engineer:implement,qa_tester,lead")
    assert [role_class(r) for r in custom] == ["plan", "implement", "verify", "integrate"]
    repo = LocalRepo(SEED)
    truth = Truth(extract(SEED), FACTS)
    m = Modifier(repo, truth, LEVELS["heavy"], JS, seed=2)
    rows, _ = run_chain(LLM(backend="mock"), repo, TASK, truth, KEYWORDS, FOCUS_FILES, mode="lean2", lockstep=m,
                        roles=parse_roles("long"))
    assert [r["role"] for r in rows] == parse_roles("long") and rows[1]["role_class"] == "plan"
    by_class = {r["role_class"]: r["prompt_tokens"] for r in rows}
    assert by_class["plan"] < by_class["implement"]               # lean2: plan-class roles get V's brief only


def test_parse_files():
    text = "toolbar.js\n```js\nconst BUTTONS = {};\n```\n**tests/export.test.js**\n```javascript\ntest()\n```"
    assert set(parse_files(text, SEED)) == {"src/components/toolbar.js", "tests/export.test.js"}
    for name, path in (("python", "taskbox/cli.py"), ("java", "src/taskbox/Commands.java"), ("cpp", "src/commands.cpp")):
        seed = load_task(name).seed()
        found = parse_files(f"File: `{path.split('/')[-1]}`\n```\nx\n```\n```\n// tests/new_test.x\ny\n```", seed)
        assert path in found, name


def test_three_way_merge():
    base = "a\nb\nc\nd\ne\n"
    merged, ok = three_way(base, "A\nb\nc\nd\ne\n", "a\nb\nc\nd\nE\n")
    assert ok and merged == "A\nb\nc\nd\nE\n"
    assert not three_way(base, "X\nb\nc\nd\ne\n", "Y\nb\nc\nd\ne\n")[1]


def test_focus_relevance_and_time_trigger():
    repo = LocalRepo(SEED)
    v = SourceOfTruth(repo, KEYWORDS)
    repo.commit("r1", rename(repo.files(), "removeTask", "deleteTask"))    # storage.js is a focus file
    repo.commit("r2", rename(repo.files(), "THEMES", "THEME_LIST"))       # theme.js is not
    assert [c.names[0] for c in v.relevant(v.diff(0), TASK, FOCUS_FILES)] == ["removeTask"]
    llm = LLM(backend="mock")
    for t_max, expect in ((None, False), (1, True)):
        repo = LocalRepo(SEED)
        truth = Truth(extract(SEED), FACTS)
        m = Modifier(repo, truth, Level("one", 20.0, {"issue": 1}, 1), JS, seed=0)   # one relevant issue at hop 1
        rows, _ = run_chain(llm, repo, TASK, truth, KEYWORDS, FOCUS_FILES, mode="v", s=5, t_max=t_max,
                            lockstep=m, rounds=1)
        assert any(r["trigger"] == "time" for r in rows) == expect


def test_feature_pr_is_auto_merged():
    llm = LLM(backend="mock")
    llm.chat = lambda system, user, agent="", **k: (
        ("src/components/toolbar.js\n```js\n" + SEED["src/components/toolbar.js"].replace(
            '"Theme": nextTheme', '"Theme": nextTheme, "Export": () => loadTasks()') + "```") if agent == "lead" else "ok",
        {"prompt_tokens": 1, "completion_tokens": 1, "tool_calls": 0, "seconds": 0.0})
    rows, meta = run_one("static", "none", 0, {"lockstep": True}, llm, llm, JS)
    assert meta["feature"]["merged"] is True and meta["feature"]["tests_pass"] in (True, None)


def test_watch_writes_a_transcript(tmp_path):
    llm = LLM(backend="mock")
    rows, meta = run_one("heavy", "lean2", 0, {"lockstep": True, "watch": True, "out": str(tmp_path)}, llm, llm,
                         load_task("python"))
    text = (tmp_path / "watch" / "heavy-lean2-run0.md").read_text()
    assert text.count("\n## ") >= len(rows) and "Repository changes since the previous subagent" in text
    assert "Synchronization:" in text and "## Done" in text


def test_llm_settings_and_cache_measurement():
    old = os.environ.pop("MODEL", None)
    try:
        try:
            LLM(backend="ollama")
            raise AssertionError("a real backend must not pick a model silently")
        except SystemExit:
            pass
    finally:
        if old is not None:
            os.environ["MODEL"] = old
    llm = LLM("qwen2.5:7b", "vllm", num_ctx=4096)
    assert llm.settings()["base_url"].endswith(":8000/v1") and llm.settings()["num_ctx"] == 4096
    assert cached_tokens({"usage": {"prompt_tokens": 900, "prompt_tokens_details": {"cached_tokens": 640}}}) == 640
    assert cached_tokens({"usage": {}, "timings": {"cache_n": 512, "prompt_n": 88}}) == 512
    assert cached_tokens({"usage": {"prompt_tokens": 10}}) is None
    llm = LLM("x", "ollama", num_ctx=1000)
    llm._check_context([{"content": "x" * 10000}])
    assert llm.overflows == 1


def test_sim_backend_and_sweep(tmp_path):
    from s_values_testing.sweep import main as sweep_main
    sweep_main(["--backend", "sim", "--runs", "2", "--s-values", "0,inf", "--t-values", "off,1",
                "--scenarios", "heavy", "--out", str(tmp_path)])
    out = next(tmp_path.iterdir())
    assert {"recommendation.json", "pareto.png", "retained_vs_s.png", "heatmap_s_t.png"} <= {p.name for p in out.iterdir()}


def test_full_experiment_writes_graphs(tmp_path):
    main(["--backend", "mock", "--runs", "1", "--scenarios", "static,heavy", "--out", str(tmp_path)])
    out = next(tmp_path.iterdir())
    assert {"info_loss_vs_hop.png", "staleness_vs_hop.png", "per_agent_loss.png", "cost.png"} <= {p.name for p in out.iterdir()}
    main(["--task", "cpp", "--backend", "mock", "--runs", "1", "--scenarios", "review", "--modes", "none,lean2",
          "--roles", "short", "--out", str(tmp_path / "cpp")])
    assert next((tmp_path / "cpp").iterdir()).joinpath("results.json").exists()


def test_crowd_of_people_changing_the_repo():
    """Several people at once: each acts in lockstep, all share one Truth, and a crowd of one is the old modifier."""
    def log_of(make):
        repo = LocalRepo(SEED)
        truth = Truth(extract(SEED), FACTS)
        m = make(repo, truth)
        for _ in range(4):
            m.step()
        return m.log, repo, truth

    single, _, _ = log_of(lambda r, t: Modifier(r, t, LEVELS["heavy"], JS, seed=3))
    one, _, _ = log_of(lambda r, t: Crowd(1, r, t, LEVELS["heavy"], JS, seed=3))
    assert [x["summary"] for x in single] == [x["summary"] for x in one]          # backward compatible
    three, repo, truth = log_of(lambda r, t: Crowd(3, r, t, LEVELS["heavy"], JS, seed=3))
    assert len(three) > len(one) and {x["actor"] for x in three} <= {"person 1", "person 2", "person 3"}
    assert len({x["actor"] for x in three}) >= 2
    assert set(truth.current.values()) <= set(extract(repo.files())) | {h.symbol for h in JS.helpers}


def test_conflicting_pr_is_rebased_onto_the_moving_main():
    repo = LocalRepo(SEED)
    base = repo.checkpoint()
    mine = {"src/storage.js": SEED["src/storage.js"].replace("function loadTasks", "// export uses this\nfunction loadTasks")}
    repo.commit("someone else", {"src/storage.js": SEED["src/storage.js"].replace("function loadTasks", "// theirs\nfunction loadTasks")})
    llm = LLM(backend="mock")
    seen = {}

    def lead(system, user, agent="", **k):
        seen["prompt"] = user
        rebased = repo.files()["src/storage.js"].replace("// theirs\n", "// theirs\n// export uses this\n")
        return f"src/storage.js\n```js\n{rebased}```", {"prompt_tokens": 1, "completion_tokens": 1, "tool_calls": 0, "seconds": 0}
    llm.chat = lead
    pr = repo.open_pr("feature", "", mine, author="taskbox-mas", base=base)
    merged, changes, pr2, info = merge_with_rebase(llm, repo, pr, mine, JS, "feature")
    assert merged and info == {"first_try": False, "rebased": True, "main": info["main"]}
    assert "AS IT IS ON MAIN NOW" in seen["prompt"]
    text = repo.files()["src/storage.js"]
    assert "// theirs" in text and "// export uses this" in text                # nobody's work was lost
    repo2 = LocalRepo(SEED)
    pr = repo2.open_pr("feature", "", mine, author="taskbox-mas", base=repo2.checkpoint())
    assert merge_with_rebase(llm, repo2, pr, mine, JS, "feature")[3] == {"first_try": True, "rebased": False}


def test_langgraph_and_langchain_engines_match_the_manual_pipeline():
    """The framework engines run the same roles with the same V logic: on the deterministic mock backend they must
    score exactly like run_chain, for every mode they support. Skipped where LangGraph/LangChain are not installed."""
    try:
        import langgraph  # noqa: F401
        import langchain.agents  # noqa: F401
    except ImportError:
        print("SKIP framework engines (pip install -r requirements-frameworks.txt)")
        return
    for mode in FRAMEWORK_MODES:
        scores = {}
        for engine in ("manual", "langgraph", "langchain"):
            repo = LocalRepo(SEED)
            truth = Truth(extract(SEED), FACTS)
            crowd = Crowd(2, repo, truth, LEVELS["heavy"], JS, seed=3)
            llm = LLM(backend="mock")
            if engine == "manual":
                rows, _ = run_chain(llm, repo, TASK, truth, KEYWORDS, FOCUS_FILES, mode=mode, lockstep=crowd)
            else:
                rows, _ = run_framework_chain(engine, llm, repo, TASK, truth, KEYWORDS, FOCUS_FILES, mode=mode,
                                              lockstep=crowd)
                assert all(r["engine"] == engine for r in rows)
            assert [r["role"] for r in rows] == stages()
            scores[engine] = [round(r["info_loss"], 6) for r in rows]
        assert scores["langgraph"] == scores["manual"] == scores["langchain"], (mode, scores)


def _ledger_run():
    from ctxdrift.ledger import Ledger
    repo = LocalRepo(SEED)
    v = SourceOfTruth(repo, KEYWORDS)
    led = Ledger(v, repo, TASK, KEYWORDS)
    focus = list(FOCUS_FILES)
    led.ingest(1, "planner", "## Plan\nRead tasks with loadTasks from src/storage.js and build CSV rows.\n"
               "Sounds good overall.\nWe keep it client-side because the page has no server.\n"
               "DECISIONS:\n- the button goes in BUTTONS\nFACTS:\n- loadTasks returns an array", focus)
    led.ingest(2, "coder", "src/utils/export.js\n```js\nexport function toCsv(tasks) {\n  return tasks.map(t => t.id);\n}\n"
               "export function downloadCsv(tasks) {\n  return toCsv(tasks);\n}\n```\nFACTS:\n- loadTasks returns an array", focus)
    led.ingest(3, "reviewer", "Looks fine.\nFACTS:\n- toCsv is in src/utils/export.js", focus)
    led.ingest(4, "coder", "src/utils/export.js\n```js\nexport function toCsv(tasks) {\n  return tasks.map(t => [t.id, t.title]);\n}\n```"
               "\nFACTS:\n- toCsv now has two columns", focus)
    return repo, v, led, focus


def test_ledger_buckets_keep_core_items_and_drop_only_proven_repeats():
    _, _, led, focus = _ledger_run()
    by_text = {it.text: it for it in led.items}
    assert by_text["the button goes in BUTTONS"].bucket == "P0"                  # labelled decision
    assert by_text["Read tasks with loadTasks from src/storage.js and build CSV rows."].bucket == "P0"
    assert by_text["We keep it client-side because the page has no server."].bucket == "P1"   # rationale
    first, second = [it for it in led.items if it.text == "loadTasks returns an array"]
    assert first.status == "duplicate" and second.also == [1]                    # repeated by stage 2: newest kept
    old = [it for it in led.items if it.kind == "code" and it.func == "toCsv" and it.stage == 2][0]
    assert old.status == "superseded"                                             # stage 4 rewrote toCsv
    shown = led.select("lead", focus, 0)
    assert "the button goes in BUTTONS" in shown and "superseded by stage 4" in shown
    assert "toCsv now has two columns" in shown                                   # recent answers in full
    assert led.stats["p0_shown"] == led.stats["p0_total"]                          # no core item dropped


def test_ledger_brings_earlier_answers_up_to_date_with_v():
    repo, v, led, focus = _ledger_run()
    repo.commit("rename", rename(repo.files(), "loadTasks", "fetchTasks"))
    num = repo.open_issue("Export must write JSON Lines", "Use JSON Lines instead of CSV rows.")
    led.ingest(5, "reviewer", "Following issue #%d: switch the export to JSON Lines.\nFACTS:\n- JSON Lines export" % num, focus)
    led.ingest(6, "coder", "Done.\nFACTS:\n- nothing new", focus)
    repo.close_issue(num)
    fixes = led.update(0, focus)
    shown = led.select("lead", focus, 0)
    assert fixes >= 1 and "fetchTasks" in shown and "loadTasks" not in shown     # stale name fixed in old items
    assert "fetchTasks" in led.answers[1][1]                                       # ...and in the stored answers
    assert f"[OUTDATED: issue #{num} was withdrawn" in shown                       # marked in place, not deleted


def test_ledger_marks_signature_changes_and_asks_about_behaviour_only_when_flagged():
    from ctxdrift.ledger import Ledger
    repo = LocalRepo(SEED)
    v = SourceOfTruth(repo, KEYWORDS)

    class Judge:
        calls = 0

        def chat(self, system, prompt, agent=None, **kw):
            Judge.calls += 1
            return "YES\npluralize now returns the word without the count", {"prompt_tokens": 50, "completion_tokens": 9}

    focus = list(FOCUS_FILES)
    for flag in (False, True):
        repo = LocalRepo(SEED)
        v = SourceOfTruth(repo, KEYWORDS)
        led = Ledger(v, repo, TASK, KEYWORDS, llm=Judge(), behavior_check=flag)
        led.ingest(1, "planner", "Use pluralize from src/utils/format.js for the count label.", focus)
        body = repo.files()["src/utils/format.js"]
        start = body.index("function pluralize")
        brace = body.index("{", start)
        end = body.index("\n}", brace) + 2
        repo.commit("pluralize: word only", {"src/utils/format.js": body[:brace + 1] + "\n  return word;\n}" + body[end:]})
        led.update(0, focus)
        marker = [it for it in led.items if "pluralize" in it.names][0].marker
        assert (marker.startswith("[BEHAVIOUR CHANGED") if flag else marker == ""), (flag, marker)
    assert Judge.calls == 1                                                       # only with the flag on


if __name__ == "__main__":
    import tempfile
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(Path(tempfile.mkdtemp())) if "tmp_path" in fn.__code__.co_varnames else fn()
            print("PASS", name)


def test_baseline_modes_restart_interval_commit():
    from github_modifier.scenarios import LEVELS
    for mode in ("restart", "interval", "commit"):
        task = load_task("javascript")
        repo = LocalRepo(task.seed())
        truth = Truth(extract(task.seed()), task.facts)
        m = Modifier(repo, truth, LEVELS["heavy"], task, LLM(backend="mock"), seed=1)
        rows, final = run_chain(LLM(backend="mock"), repo, task.text, truth, task.keywords, task.focus, mode=mode,
                                lockstep=m, max_restarts=2, sync_every=2)
        assert final and rows[-1]["role"] == "lead", mode
        triggers = {r["trigger"] for r in rows}
        if mode == "restart":
            n = sum(r["trigger"] == "restart" for r in rows)
            assert 1 <= n == rows[-1]["restarts"] <= 2 and len(rows) > 7      # discarded stages stay in the rows
        else:
            assert mode in triggers, (mode, triggers)
            assert any(r["update_tokens"] for r in rows), mode
