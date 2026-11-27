package taskbox;

import java.nio.file.Path;
import java.util.List;

/** A CLI command: receives the remaining arguments and the tasks file, returns an exit code. */
@FunctionalInterface
public interface Command {
    int run(List<String> args, Path path);
}
