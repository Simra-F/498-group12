# Architecture

```
taskbox/cli.py      parses arguments, looks the command up in COMMANDS, calls its handler
taskbox/storage.py  the only module that reads or writes the tasks file
taskbox/filters.py  pure functions over task lists
taskbox/format.py   pure formatting helpers
```

A task is a dict: `{"id": int, "title": str, "done": bool, "created_at": int}` (epoch milliseconds).
