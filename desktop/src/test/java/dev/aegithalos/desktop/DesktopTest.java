package dev.aegithalos.desktop;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

import static java.nio.charset.StandardCharsets.UTF_8;
import static org.junit.jupiter.api.Assertions.*;

class DesktopTest {
    @TempDir
    Path directory;

    @Test
    void realPlaybackMatchesEveryReferenceLineInBothModes() throws IOException {
        String script = "NONE\nRIGHT\nATTACK\nATTACK\nLEFT\nATTACK\nNONE\nNONE\n";
        String expected = """
                {"tick":0,"input":"NONE","state":{"x":0,"attackTicks":0},"events":[],"coverage":[]}
                {"tick":1,"input":"RIGHT","state":{"x":1,"attackTicks":0},"events":[],"coverage":["move"]}
                {"tick":2,"input":"ATTACK","state":{"x":1,"attackTicks":2},"events":["ATTACK"],"coverage":["attack"]}
                {"tick":3,"input":"ATTACK","state":{"x":1,"attackTicks":1},"events":[],"coverage":[]}
                {"tick":4,"input":"LEFT","state":{"x":0,"attackTicks":0},"events":["ATTACK_END"],"coverage":["move"]}
                {"tick":5,"input":"ATTACK","state":{"x":0,"attackTicks":2},"events":["ATTACK"],"coverage":["attack"]}
                {"tick":6,"input":"NONE","state":{"x":0,"attackTicks":1},"events":[],"coverage":[]}
                {"tick":7,"input":"NONE","state":{"x":0,"attackTicks":0},"events":["ATTACK_END"],"coverage":[]}
                """;
        Path inputs = Files.writeString(directory.resolve("입력 파일.txt"), script, UTF_8);
        Path hidden = directory.resolve("traces/hidden.jsonl");
        Desktop.main(new String[]{inputs.toString(), hidden.toString()});
        assertArrayEquals(expected.getBytes(UTF_8), Files.readAllBytes(hidden));

        String alternate = "\uFEFF" + script.stripTrailing().replace("\n", "\r\n");
        Files.writeString(inputs, alternate, UTF_8);
        Path visible = directory.resolve("visible.jsonl");
        Desktop.main(new String[]{inputs.toString(), visible.toString(), "show"});
        assertArrayEquals(expected.getBytes(UTF_8), Files.readAllBytes(visible));
    }

    @Test
    void hiddenPlaybackRendersAttacksAtBothLimits() throws IOException {
        String script = "LEFT\r".repeat(5) + "ATTACK\r" + "RIGHT\r".repeat(9) + "ATTACK";
        Path inputs = Files.writeString(directory.resolve("limits.txt"), script, UTF_8);
        Path output = Files.writeString(directory.resolve("trace.jsonl"), "old trace");
        Desktop.run(inputs, output, false);
        List<String> lines = Files.readAllLines(output, UTF_8);
        assertEquals(16, lines.size());
        assertEquals("""
                {"tick":5,"input":"ATTACK","state":{"x":-4,"attackTicks":2},"events":["ATTACK"],"coverage":["attack"]}""",
                lines.get(5));
        assertEquals("""
                {"tick":15,"input":"ATTACK","state":{"x":4,"attackTicks":2},"events":["ATTACK"],"coverage":["attack"]}""",
                lines.get(15));
    }

    @Test
    void rejectsMissingExtraAndUnknownArguments() {
        assertThrows(IllegalArgumentException.class, () -> Desktop.main(new String[]{}));
        assertThrows(IllegalArgumentException.class, () -> Desktop.main(new String[]{"in"}));
        assertThrows(IllegalArgumentException.class, () -> Desktop.main(new String[]{"in", "out", "SHOW"}));
        assertThrows(IllegalArgumentException.class, () -> Desktop.main(new String[]{"in", "out", "show", "extra"}));
    }

    @Test
    void invalidScriptsCannotReplaceAnExistingTrace() throws IOException {
        Path inputs = directory.resolve("script.txt");
        Path output = Files.writeString(directory.resolve("trace.jsonl"), "original");
        for (String bad : List.of("", "\n", "RIGHT\n\n", "left", " NONE", "RIGHT ", "LEFT ATTACK",
                "ATTACK\r# comment", "NONE\n\uFEFFLEFT", "RIGHT\n미등록")) {
            Files.writeString(inputs, bad, UTF_8);
            IOException error = assertThrows(IOException.class, () -> Desktop.run(inputs, output, false), bad);
            assertTrue(error.getMessage().contains("입력"), error::toString);
            assertEquals("original", Files.readString(output));
        }
        Files.write(inputs, new byte[]{(byte) 0xC3, 0x28});
        assertThrows(java.nio.charset.MalformedInputException.class, () -> Desktop.run(inputs, output, false));
        assertEquals("original", Files.readString(output));
    }

    @Test
    void outputCannotOverwriteItsOwnInput() throws IOException {
        Path inputs = Files.writeString(directory.resolve("script.txt"), "LEFT");
        assertThrows(IOException.class, () -> Desktop.run(inputs, inputs, false));
        assertEquals("LEFT", Files.readString(inputs));
    }
}
