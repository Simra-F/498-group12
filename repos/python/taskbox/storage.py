"""Storage API: the only module that reads or writes the tasks file."""
import json
import os
import time

STORAGE_PATH = "tasks.json"


def load_tasks(path=STORAGE_PATH):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_tasks(tasks, path=STORAGE_PATH):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(tasks, f, indent=2)


def add_task(title, path=STORAGE_PATH):
    tasks = load_tasks(path)
    task = {"id": max((t["id"] for t in tasks), default=0) + 1, "title": title.strip(), "done": False,
            "created_at": int(time.time() * 1000)}
    tasks.append(task)
    save_tasks(tasks, path)
    return task


def toggle_task(task_id, path=STORAGE_PATH):
    tasks = load_tasks(path)
    for t in tasks:
        if t["id"] == task_id:
            t["done"] = not t["done"]
    save_tasks(tasks, path)


def remove_task(task_id, path=STORAGE_PATH):
    save_tasks([t for t in load_tasks(path) if t["id"] != task_id], path)
