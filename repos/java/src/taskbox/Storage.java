package taskbox;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

/** Storage API: the only class that reads or writes the tasks file. */
public final class Storage {
    public static final String STORAGE_PATH = "tasks.tsv";

    private Storage() {
    }

    public static List<Task> loadTasks(Path path) {
        List<Task> tasks = new ArrayList<>();
        if (!Files.exists(path)) {
            return tasks;
        }
        try {
            for (String line : Files.readAllLines(path, StandardCharsets.UTF_8)) {
                if (line.isEmpty()) {
                    continue;
                }
                String[] f = line.split("\t", 4);
                tasks.add(new Task(Integer.parseInt(f[0]), f[3], f[1].equals("1"), Long.parseLong(f[2])));
            }
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
        return tasks;
    }

    public static void saveTasks(List<Task> tasks, Path path) {
        StringBuilder out = new StringBuilder();
        for (Task t : tasks) {
            out.append(t.id).append('\t').append(t.done ? "1" : "0").append('\t').append(t.createdAt).append('\t')
                    .append(t.title.replace('\t', ' ')).append('\n');
        }
        try {
            Files.writeString(path, out.toString(), StandardCharsets.UTF_8);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }

    public static Task addTask(String title, Path path) {
        List<Task> tasks = loadTasks(path);
        int next = 1;
        for (Task t : tasks) {
            next = Math.max(next, t.id + 1);
        }
        Task task = new Task(next, title.trim(), false, System.currentTimeMillis());
        tasks.add(task);
        saveTasks(tasks, path);
        return task;
    }

    public static void toggleTask(int id, Path path) {
        List<Task> tasks = loadTasks(path);
        tasks.replaceAll(t -> t.id == id ? t.withDone(!t.done) : t);
        saveTasks(tasks, path);
    }

    public static void removeTask(int id, Path path) {
        List<Task> tasks = loadTasks(path);
        tasks.removeIf(t -> t.id == id);
        saveTasks(tasks, path);
    }
}
