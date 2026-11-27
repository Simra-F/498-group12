from taskbox.filters import apply_filter, count_remaining

TASKS = [{"id": 1, "title": "a", "done": False}, {"id": 2, "title": "b", "done": True}]


def test_apply_filter():
    assert [t["id"] for t in apply_filter(TASKS, "active")] == [1]
    assert [t["id"] for t in apply_filter(TASKS, "done")] == [2]


def test_count_remaining():
    assert count_remaining(TASKS) == 1
