package taskbox;

import java.nio.file.Path;
import java.util.Arrays;
import java.util.List;

/** Entry point: taskbox <command> [args...] */
public final class Main {
    private Main() {
    }

    public static void main(String[] argv) {
        if (argv.length == 0 || !Commands.COMMANDS.containsKey(argv[0])) {
            System.err.println("usage: taskbox <" + String.join("|", Commands.COMMANDS.keySet()) + "> [args...]");
            System.exit(2);
        }
        List<String> rest = Arrays.asList(argv).subList(1, argv.length);
        System.exit(Commands.COMMANDS.get(argv[0]).run(rest, Path.of(Storage.STORAGE_PATH)));
    }
}
