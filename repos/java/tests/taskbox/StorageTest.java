package taskbox;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

public final class StorageTest {
    private StorageTest() {
    }

    public static void testAddAndLoad() throws IOException {
        Path path = Files.createTempDirectory("taskbox").resolve("tasks.tsv");
        Storage.addTask("Write docs", path);
        Check.equal(1, Storage.loadTasks(path).size());
        Check.equal("Write docs", Storage.loadTasks(path).get(0).title);
    }

    public static void testToggleAndRemove() throws IOException {
        Path path = Files.createTempDirectory("taskbox").resolve("tasks.tsv");
        Task task = Storage.addTask("A", path);
        Storage.toggleTask(task.id, path);
        Check.isTrue(Storage.loadTasks(path).get(0).done, "task should be done");
        Storage.removeTask(task.id, path);
        Check.equal(0, Storage.loadTasks(path).size());
    }
}
