from taskbox import storage


def test_add_and_load(tmp_path):
    path = tmp_path / "tasks.json"
    storage.add_task("Write docs", path)
    tasks = storage.load_tasks(path)
    assert [t["title"] for t in tasks] == ["Write docs"] and tasks[0]["done"] is False


def test_toggle_and_remove(tmp_path):
    path = tmp_path / "tasks.json"
    task = storage.add_task("A", path)
    storage.toggle_task(task["id"], path)
    assert storage.load_tasks(path)[0]["done"] is True
    storage.remove_task(task["id"], path)
    assert storage.load_tasks(path) == []
