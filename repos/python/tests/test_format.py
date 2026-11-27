from taskbox.format import format_task, pluralize


def test_pluralize():
    assert pluralize(1, "task") == "1 task"
    assert pluralize(3, "task") == "3 tasks"


def test_format_task():
    assert format_task({"id": 2, "title": "b", "done": True}) == "[x] 2: b"
