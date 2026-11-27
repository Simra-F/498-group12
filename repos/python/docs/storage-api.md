# Storage API (`taskbox/storage.py`)

| Function | Does |
|---|---|
| `load_tasks(path=STORAGE_PATH)` | returns the list of tasks (empty if the file does not exist) |
| `save_tasks(tasks, path=STORAGE_PATH)` | writes the list |
| `add_task(title, path=STORAGE_PATH)` | appends a task and returns it |
| `toggle_task(task_id, path=STORAGE_PATH)` | flips `done` |
| `remove_task(task_id, path=STORAGE_PATH)` | deletes a task |

Nothing outside this module may open the tasks file.
