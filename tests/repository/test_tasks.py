from ctxdrift.repository.repo import parse_files, three_way
from ctxdrift.run_experiment import run_tests
from ctxdrift.repository.symbols import extract, renameable
from ctxdrift.repository.taskspec import available, load_task

from common import SEED


def test_task_files_and_seed_symbols():
    assert set(available()) >= {"javascript", "python", "java", "cpp"}
    assert {"loadTasks", "BUTTONS", "STORAGE_KEY", "renderTasks"} <= set(extract(SEED))
    expect = {"python": {"load_tasks", "COMMANDS", "STORAGE_PATH"}, "java": {"loadTasks", "COMMANDS", "Storage"},
              "cpp": {"loadTasks", "COMMANDS", "STORAGE_PATH", "Task"}}
    for name, names in expect.items():
        t = load_task(name)
        assert names <= set(extract(t.seed())), name
        assert "Storage" not in renameable(t.seed()) and "main" not in renameable(t.seed())
        assert len(t.facts) == 5 and len(t.requirements) == 3 and t.rules_file == "CONTRIBUTING.md"
        assert t.display_name in t.system_prompt


def test_every_seed_passes_its_own_tests():
    for name in available():
        t = load_task(name)
        ok, why = run_tests(t.seed(), t)
        assert ok in (True, None), f"{name}: {why}"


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
