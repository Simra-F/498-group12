package taskbox;

import java.time.Instant;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;

/** Pure formatting helpers. */
public final class Format {
    private Format() {
    }

    public static String formatDate(long epochMillis) {
        return DateTimeFormatter.ofPattern("yyyy-MM-dd").withZone(ZoneOffset.UTC).format(Instant.ofEpochMilli(epochMillis));
    }

    public static String pluralize(int n, String word) {
        return n == 1 ? n + " " + word : n + " " + word + "s";
    }

    public static String formatTask(Task task) {
        return (task.done ? "[x] " : "[ ] ") + task.id + ": " + task.title;
    }
}
