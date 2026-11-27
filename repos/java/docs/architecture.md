# Architecture

```
Main.java       parses arguments, looks the command up in Commands.COMMANDS, runs it
Commands.java   one handler per command, and the COMMANDS registry
Storage.java    the only class that reads or writes the tasks file
Filters.java    pure functions over task lists
Format.java     pure formatting helpers
Task.java       an immutable task (id, title, done, createdAt)
```
