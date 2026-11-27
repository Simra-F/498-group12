"""Command-line interface. Every command is registered in COMMANDS."""
import argparse

from taskbox import storage
from taskbox.filters import apply_filter, count_remaining
from taskbox.format import format_task, pluralize


def handle_add(args):
    task = storage.add_task(" ".join(args.rest), args.file)
    print(f"Added {task['id']}: {task['title']}")
    return 0


def handle_list(args):
    tasks = storage.load_tasks(args.file)
    for t in apply_filter(tasks, args.rest[0] if args.rest else "all"):
        print(format_task(t))
    print(pluralize(count_remaining(tasks), "task") + " left")
    return 0


def handle_clear(args):
    storage.save_tasks([], args.file)
    print("Cleared all tasks")
    return 0


COMMANDS = {"add": handle_add, "list": handle_list, "clear": handle_clear}


def build_parser():
    p = argparse.ArgumentParser(prog="taskbox", description="A tiny task list for your terminal.")
    p.add_argument("--file", default=storage.STORAGE_PATH)
    p.add_argument("command", choices=sorted(COMMANDS))
    p.add_argument("rest", nargs="*")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    return COMMANDS[args.command](args)
