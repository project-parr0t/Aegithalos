package dev.aegithalos.desktop;

import com.fasterxml.jackson.databind.ObjectMapper;
import dev.aegithalos.desktop.Simulation.Input;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.ArrayList;
import java.util.List;

import static java.nio.charset.StandardCharsets.UTF_8;

public final class Desktop {
    private static final ObjectMapper JSON = new ObjectMapper();

    private Desktop() {}

    public static void main(String[] args) throws IOException {
        if (args.length < 2 || args.length > 3 || (args.length == 3 && !"show".equals(args[2]))) {
            throw new IllegalArgumentException("Desktop <inputs> <output> [show] 형식으로 실행하세요.");
        }
        run(Path.of(args[0]), Path.of(args[1]), args.length == 3);
    }

    public static void run(Path inputs, Path output, boolean visible) throws IOException {
        if (Files.exists(output) && (Files.isSameFile(inputs, output) || !Files.isRegularFile(output))) {
            throw new IOException("추적 파일은 입력과 다른 일반 파일이어야 합니다.");
        }
        List<Input> script = readScript(inputs);
        Path parent = output.toAbsolutePath().getParent();
        Files.createDirectories(parent);
        Path pending = Files.createTempFile(parent, ".aegithalos-", ".tmp");
        try {
            replay(script, pending, visible);
            Files.move(pending, output, StandardCopyOption.REPLACE_EXISTING);
        } finally {
            Files.deleteIfExists(pending);
        }
    }

    private static List<Input> readScript(Path inputs) throws IOException {
        List<Input> script = new ArrayList<>();
        try (var reader = Files.newBufferedReader(inputs, UTF_8)) {
            String line;
            while ((line = reader.readLine()) != null) {
                if (script.isEmpty() && line.startsWith("\uFEFF")) {
                    line = line.substring(1);
                }
                try {
                    script.add(Input.valueOf(line));
                } catch (IllegalArgumentException e) {
                    throw new IOException("잘못된 입력 토큰 (" + (script.size() + 1) + "행)", e);
                }
            }
        }
        if (script.isEmpty()) {
            throw new IOException("입력 파일이 비어 있습니다.");
        }
        return script;
    }

    private static void replay(List<Input> script, Path pending, boolean visible) throws IOException {
        Simulation simulation = new Simulation();
        try (var writer = Files.newBufferedWriter(pending, UTF_8);
             var window = ReplayWindow.open(visible);
             var scene = new Scene()) {
            for (Input input : script) {
                Simulation.Trace trace = simulation.step(input);
                scene.render(trace);
                window.present();
                writer.write(JSON.writeValueAsString(trace));
                writer.write('\n');
            }
            window.waitWhileVisible(2.0);
        } catch (LinkageError e) {
            throw new IOException("LWJGL 네이티브 라이브러리를 불러올 수 없습니다.", e);
        }
    }
}
