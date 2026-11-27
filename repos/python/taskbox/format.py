"""Pure formatting helpers."""
from datetime import datetime, timezone


def format_date(epoch_ms):
    return datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def pluralize(n, word):
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def format_task(task):
    box = "[x]" if task["done"] else "[ ]"
    return f"{box} {task['id']}: {task['title']}"
