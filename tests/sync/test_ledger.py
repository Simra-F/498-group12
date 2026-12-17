from ctxdrift.sync.ledger import RULES, Ledger
from ctxdrift.repository.repo import LocalRepo
from ctxdrift.sync.source_of_truth import SourceOfTruth
from ctxdrift.repository.symbols import rename

from common import FOCUS, KEYWORDS, SEED, TASK


def ledger(**kw):
    repo = LocalRepo(SEED)
    v = SourceOfTruth(repo, KEYWORDS)
    return repo, v, Ledger(v, repo, TASK, KEYWORDS, **kw)


def four_stages():
    repo, v, led = ledger()
    led.ingest(1, "planner", "## Plan\nRead tasks with loadTasks from src/storage.js and build CSV rows.\n"
               "Sounds good overall.\nWe keep it client-side because the page has no server.\n"
               "DECISIONS:\n- the button goes in BUTTONS\nFACTS:\n- loadTasks returns an array", FOCUS)
    led.ingest(2, "coder", "src/utils/export.js\n```js\nexport function toCsv(tasks) {\n  return tasks.map(t => t.id);\n}\n"
               "export function downloadCsv(tasks) {\n  return toCsv(tasks);\n}\n```\nFACTS:\n- loadTasks returns an array", FOCUS)
    led.ingest(3, "reviewer", "Looks fine.\nFACTS:\n- toCsv is in src/utils/export.js", FOCUS)
    led.ingest(4, "coder", "src/utils/export.js\n```js\nexport function toCsv(tasks) {\n  return tasks.map(t => [t.id, t.title]);\n}\n```"
               "\nFACTS:\n- toCsv now has two columns", FOCUS)
    return repo, v, led


def nine_long_stages(budget=None, cut=False, llm=None):
    _, _, led = ledger(llm=llm, budget=budget, cut=cut)
    for stage in range(1, 10):
        role = ("planner", "researcher", "coder")[stage - 1] if stage < 4 else ("coder", "reviewer")[stage % 2]
        filler = "\n".join(f"The team talked about item {stage}-{k} at length in the morning meeting today." for k in range(6))
        led.ingest(stage, role, f"## Notes from stage {stage}\n{filler}\n"
                   f"We keep the export client-side because stage {stage} found no server.\n"
                   f"DECISIONS:\n- stage {stage}: read tasks with loadTasks and register the button in BUTTONS\n"
                   f"FACTS:\n- stage {stage} relies on src/storage.js", FOCUS)
    return led


def test_buckets_keep_core_items_and_drop_only_proven_repeats():
    _, _, led = four_stages()
    by_text = {it.text: it for it in led.items}
    assert by_text["the button goes in BUTTONS"].bucket == "P0"
    assert by_text["Read tasks with loadTasks from src/storage.js and build CSV rows."].bucket == "P0"
    assert by_text["We keep it client-side because the page has no server."].bucket == "P1"
    first, second = [it for it in led.items if it.text == "loadTasks returns an array"]
    assert first.status == "duplicate" and second.also == [1]
    old = [it for it in led.items if it.kind == "code" and it.func == "toCsv" and it.stage == 2][0]
    assert old.status == "superseded"
    shown = led.select("lead", FOCUS, 0)
    assert "the button goes in BUTTONS" in shown and "superseded by stage 4" in shown
    assert "toCsv now has two columns" in shown
    assert led.stats["p0_shown"] == led.stats["p0_total"]


def test_earlier_answers_are_brought_up_to_date_with_v():
    repo, v, led = four_stages()
    repo.commit("rename", rename(repo.files(), "loadTasks", "fetchTasks"))
    num = repo.open_issue("Export must write JSON Lines", "Use JSON Lines instead of CSV rows.")
    led.ingest(5, "reviewer", f"Following issue #{num}: switch the export to JSON Lines.\nFACTS:\n- JSON Lines export", FOCUS)
    led.ingest(6, "coder", "Done.\nFACTS:\n- nothing new", FOCUS)
    repo.close_issue(num)
    fixes = led.update(FOCUS)
    shown = led.select("lead", FOCUS, 0)
    assert fixes >= 1 and "fetchTasks" in shown and "loadTasks" not in shown
    assert "fetchTasks" in led.answers[1][1]
    assert f"[OUTDATED: issue #{num} was withdrawn" in shown


def test_behaviour_change_is_checked_only_with_the_flag():
    class Judge:
        calls = 0

        def chat(self, system, prompt, agent=None, **kw):
            Judge.calls += 1
            return "YES\npluralize now returns the word without the count", {"prompt_tokens": 50, "completion_tokens": 9}

    for flag in (False, True):
        repo, v, led = ledger(llm=Judge(), behavior_check=flag)
        led.ingest(1, "planner", "Use pluralize from src/utils/format.js for the count label.", FOCUS)
        body = repo.files()["src/utils/format.js"]
        brace = body.index("{", body.index("function pluralize"))
        end = body.index("\n}", brace) + 2
        repo.commit("pluralize: word only", {"src/utils/format.js": body[:brace + 1] + "\n  return word;\n}" + body[end:]})
        led.update(FOCUS)
        marker = [it for it in led.items if "pluralize" in it.names][0].marker
        assert marker.startswith("[BEHAVIOUR CHANGED") if flag else marker == "", (flag, marker)
    assert Judge.calls == 1


def test_tight_budget_drops_low_items_but_never_core_ones():
    big = nine_long_stages(budget=5000)
    big.select("lead", FOCUS, 0)
    assert big.stats["dropped"] == 0
    tight = nine_long_stages(budget=150)
    tight.select("lead", FOCUS, 0)
    st = tight.stats
    assert st["dropped"] > 0 and st["pool"] > st["budget"]
    assert st["p0_shown"] == st["p0_total"] > 0
    cut = nine_long_stages(budget=150, cut=True)
    shown = cut.select("lead", FOCUS, 0)
    assert cut.stats["p0_shown"] < cut.stats["p0_total"]
    assert "stage 1: read tasks with loadTasks" not in shown and "cut to the budget" in shown


def test_unsure_items_get_one_llm_label_call_only_when_they_would_be_cut():
    class Labeller:
        prompts = []

        def chat(self, system, prompt, agent=None, **kw):
            Labeller.prompts.append((agent, prompt))
            nums = [line.split(":")[0] for line in prompt.splitlines() if line.split(":")[0].isdigit()]
            return "\n".join(f"{n}: {'core' if i == 0 else 'redundant'}" for i, n in enumerate(nums)), {}

    old = RULES["llm_unsure_tokens"]
    RULES["llm_unsure_tokens"] = 20
    try:
        led = nine_long_stages(budget=150, llm=Labeller())
        texts = {it.id: it.text for it in led.items}
        assert any(it.bucket == "unsure" for it in led.items)
        led.select("lead", FOCUS, 0)
        assert [a for a, _ in Labeller.prompts] == ["ledger-label"]
        assert led.stats["unsure_labelled"] > 0 and led.take_llm_stats()["ledger-label"] == 1
        assert all(texts[it.id] == it.text for it in led.items)
        roomy = nine_long_stages(budget=5000, llm=Labeller())
        roomy.select("lead", FOCUS, 0)
        assert len(Labeller.prompts) == 1
    finally:
        RULES["llm_unsure_tokens"] = old
