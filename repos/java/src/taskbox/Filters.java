package taskbox;

import java.util.List;
import java.util.Map;
import java.util.function.Predicate;
import java.util.stream.Collectors;

/** Pure filters over task lists. */
public final class Filters {
    public static final Map<String, Predicate<Task>> FILTERS = Map.of(
            "all", t -> true,
            "active", t -> !t.done,
            "done", t -> t.done);

    private Filters() {
    }

    public static List<Task> applyFilter(List<Task> tasks, String name) {
        Predicate<Task> keep = FILTERS.getOrDefault(name, FILTERS.get("all"));
        return tasks.stream().filter(keep).collect(Collectors.toList());
    }

    public static int countRemaining(List<Task> tasks) {
        return (int) tasks.stream().filter(t -> !t.done).count();
    }
}
