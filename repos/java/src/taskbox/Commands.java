package taskbox;

import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/** Command handlers. Every command is registered in COMMANDS. */
public final class Commands {
    private Commands() {
    }

    public static int handleAdd(List<String> args, Path path) {
        Task task = Storage.addTask(String.join(" ", args), path);
        System.out.println("Added " + task.id + ": " + task.title);
        return 0;
    }

    public static int handleList(List<String> args, Path path) {
        List<Task> tasks = Storage.loadTasks(path);
        for (Task t : Filters.applyFilter(tasks, args.isEmpty() ? "all" : args.get(0))) {
            System.out.println(Format.formatTask(t));
        }
        System.out.println(Format.pluralize(Filters.countRemaining(tasks), "task") + " left");
        return 0;
    }

    public static int handleClear(List<String> args, Path path) {
        Storage.saveTasks(new ArrayList<>(), path);
        System.out.println("Cleared all tasks");
        return 0;
    }

    public static final Map<String, Command> COMMANDS = Map.of(
            "add", Commands::handleAdd,
            "list", Commands::handleList,
            "clear", Commands::handleClear);
}
