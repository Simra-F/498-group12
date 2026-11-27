# Storage API (`src/taskbox/Storage.java`)

| Method | Does |
|---|---|
| `loadTasks(Path path)` | returns the list of tasks (empty if the file does not exist) |
| `saveTasks(List<Task> tasks, Path path)` | writes the list |
| `addTask(String title, Path path)` | appends a task and returns it |
| `toggleTask(int id, Path path)` | flips `done` |
| `removeTask(int id, Path path)` | deletes a task |

File format: one task per line, `id<TAB>done<TAB>createdAt<TAB>title`. Nothing outside this class may open the file.
