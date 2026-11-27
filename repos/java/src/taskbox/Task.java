package taskbox;

/** An immutable task. */
public final class Task {
    public final int id;
    public final String title;
    public final boolean done;
    public final long createdAt;

    public Task(int id, String title, boolean done, long createdAt) {
        this.id = id;
        this.title = title;
        this.done = done;
        this.createdAt = createdAt;
    }

    public Task withDone(boolean value) {
        return new Task(id, title, value, createdAt);
    }
}
