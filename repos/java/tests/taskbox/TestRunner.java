package taskbox;

import java.io.IOException;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.stream.Stream;

/** Runs every public static void test*() method of every compiled class named *Test (TAP-style output). */
public final class TestRunner {
    private TestRunner() {
    }

    public static void main(String[] args) throws IOException {
        Path root = Path.of(args.length > 0 ? args[0] : "build");
        List<String> classes = new ArrayList<>();
        try (Stream<Path> files = Files.walk(root)) {
            files.filter(p -> p.toString().endsWith("Test.class")).sorted().forEach(p ->
                    classes.add(root.relativize(p).toString().replace(".class", "").replace('/', '.').replace('\\', '.')));
        }
        int n = 0;
        int failed = 0;
        for (String name : classes) {
            Class<?> cls;
            try {
                cls = Class.forName(name);
            } catch (ClassNotFoundException e) {
                continue;
            }
            for (Method m : cls.getDeclaredMethods()) {
                if (!m.getName().startsWith("test") || !Modifier.isStatic(m.getModifiers()) || m.getParameterCount() != 0) {
                    continue;
                }
                n++;
                try {
                    m.invoke(null);
                    System.out.println("ok " + n + " - " + cls.getSimpleName() + "." + m.getName());
                } catch (InvocationTargetException | IllegalAccessException e) {
                    failed++;
                    Throwable cause = e.getCause() != null ? e.getCause() : e;
                    System.out.println("not ok " + n + " - " + cls.getSimpleName() + "." + m.getName() + ": " + cause);
                }
            }
        }
        System.out.println("# " + (n - failed) + "/" + n + " passed");
        System.exit(failed == 0 && n > 0 ? 0 : 1);
    }
}
