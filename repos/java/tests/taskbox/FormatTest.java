package taskbox;

public final class FormatTest {
    private FormatTest() {
    }

    public static void testPluralize() {
        Check.equal("1 task", Format.pluralize(1, "task"));
        Check.equal("3 tasks", Format.pluralize(3, "task"));
    }

    public static void testFormatTask() {
        Check.equal("[x] 2: b", Format.formatTask(new Task(2, "b", true, 0)));
    }
}
