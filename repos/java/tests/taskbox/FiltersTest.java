package taskbox;

import java.util.List;

public final class FiltersTest {
    private static final List<Task> TASKS = List.of(new Task(1, "a", false, 0), new Task(2, "b", true, 0));

    private FiltersTest() {
    }

    public static void testApplyFilter() {
        Check.equal(1, Filters.applyFilter(TASKS, "active").get(0).id);
        Check.equal(2, Filters.applyFilter(TASKS, "done").get(0).id);
    }

    public static void testCountRemaining() {
        Check.equal(1, Filters.countRemaining(TASKS));
    }
}
