package dev.aegithalos.desktop;

import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.nio.ByteBuffer;

import static org.junit.jupiter.api.Assertions.assertThrows;

class SceneTest {
    @Test
    void readbackRejectsSwappedSkyAndDeckAndMissingBlade() throws IOException {
        Simulation simulation = new Simulation();
        simulation.step(Simulation.Input.RIGHT);
        var attack = simulation.step(Simulation.Input.ATTACK);

        // Independent RGBA samples in OpenGL row order for x = 1, attackTicks = 2.
        ByteBuffer pixels = ByteBuffer.allocate(320 * 180 * 4);
        pixels.putInt((173 * 320 + 6) * 4, 0x101933FF);
        pixels.putInt((5 * 320 + 6) * 4, 0x192840FF);
        pixels.putInt((90 * 320 + 192) * 4, 0xE3F5F3FF);
        pixels.putInt((80 * 320 + 198) * 4, 0x52F3E1FF);
        pixels.putInt((67 * 320 + 214) * 4, 0xFFF4BBFF);
        Scene.verifyFrame(pixels, attack);

        pixels.putInt((67 * 320 + 214) * 4, 0x364872FF);
        assertThrows(IOException.class, () -> Scene.verifyFrame(pixels, attack));
        pixels.putInt((67 * 320 + 214) * 4, 0xFFF4BBFF);
        pixels.putInt((173 * 320 + 6) * 4, 0x192840FF);
        pixels.putInt((5 * 320 + 6) * 4, 0x101933FF);
        assertThrows(IOException.class, () -> Scene.verifyFrame(pixels, attack));
    }
}
