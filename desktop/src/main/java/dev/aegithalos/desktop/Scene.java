package dev.aegithalos.desktop;

import java.io.IOException;
import java.nio.ByteBuffer;

import static org.lwjgl.opengl.GL30C.*;

final class Scene implements AutoCloseable {
    static final int WIDTH = 320;
    static final int HEIGHT = 180;
    private static final int SKY = 0x101933;
    private static final int HORIZON = 0x364872;
    private static final int DECK = 0x192840;
    private static final int SHELL = 0xE3F5F3;
    private static final int BLADE = 0xFFF4BB;
    private static final int CYAN = 0x52F3E1;
    private static final int AMBER = 0xFF9C50;

    private final int frame = glGenFramebuffers();
    private final int color = glGenRenderbuffers();
    private final ByteBuffer pixels = ByteBuffer.allocateDirect(WIDTH * HEIGHT * 4);

    Scene() throws IOException {
        glBindFramebuffer(GL_FRAMEBUFFER, frame);
        glBindRenderbuffer(GL_RENDERBUFFER, color);
        glRenderbufferStorage(GL_RENDERBUFFER, GL_RGBA8, WIDTH, HEIGHT);
        glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, color);
        int status = glCheckFramebufferStatus(GL_FRAMEBUFFER);
        if (status != GL_FRAMEBUFFER_COMPLETE) {
            close();
            throw new IOException("프레임버퍼 생성 실패, 상태 코드 " + status);
        }
        glDisable(GL_DITHER);
    }

    void render(Simulation.Trace trace) throws IOException {
        glBindFramebuffer(GL_FRAMEBUFFER, frame);
        glEnable(GL_SCISSOR_TEST);
        landscape();
        robot(160 + 32 * trace.state().x(), trace.state().attackTicks() > 0);
        glDisable(GL_SCISSOR_TEST);
        glReadPixels(0, 0, WIDTH, HEIGHT, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
        int error = glGetError();
        if (error != GL_NO_ERROR) {
            throw new IOException("틱 " + trace.tick() + " 렌더링 실패, GL 오류 코드 " + error);
        }
        verifyFrame(pixels, trace);
    }

    private static void landscape() {
        rect(0, 0, WIDTH, HEIGHT, SKY);
        for (int i = 0; i < 24; i++) {
            rect(10 + i * 73 % 300, 8 + i * 29 % 59, 2, 2, 0x88A5CF);
        }
        rect(0, 70, WIDTH, 24, 0x23315B);
        rect(0, 94, WIDTH, 46, HORIZON);
        for (int y = -18; y <= 18; y += 2) {
            int radius = (int) Math.sqrt(19 * 19 - y * y);
            if (y < 6 || y % 4 == 0) {
                rect(254 - radius, 50 + y, radius * 2, 2, AMBER);
            }
        }
        for (int x = 0; x < WIDTH; x += 16) {
            int h = 6 + x * 7 % 17;
            rect(x, 140 - h, 14, h, 0x243555);
            rect(x + 3, 143 - h, 3, 2, 0x6497B4);
        }
        rect(0, 140, WIDTH, 40, DECK);
        rect(0, 140, WIDTH, 2, CYAN);
        for (int x = 32; x < WIDTH; x += 32) {
            rect(x - 2, 147, 4, 3, 0x6697B3);
        }
    }

    private static void robot(int x, boolean attacking) {
        rect(x - 17, 137, 34, 3, SKY);
        rect(x - 11, 129, 8, 10, SHELL);
        rect(x + 3, 129, 8, 10, SHELL);
        rect(x - 10, 112, 20, 19, 0x6098B2);
        rect(x - 6, 115, 12, 12, SKY);
        rect(x - 3, 118, 6, 6, CYAN);
        rect(x - 21, 109, 32, 5, AMBER);
        rect(x - 25, 106, 9, 5, AMBER);
        rect(x - 2, 80, 4, 10, 0x6098B2);
        rect(x - 3, 77, 6, 6, AMBER);
        rect(x - 10, 87, 20, 22, SHELL);
        rect(x - 14, 91, 28, 15, SHELL);
        rect(x - 9, 94, 21, 11, SKY);
        rect(x - 4, 96, 3, 6, CYAN);
        rect(x + 5, 96, 3, 6, CYAN);
        rect(x + 10, 116, 6, 8, SHELL);
        if (attacking) {
            rect(x + 13, 107, 4, 14, AMBER);
            rect(x + 17, 109, 12, 7, AMBER);
            rect(x + 17, 111, 14, 3, BLADE);
        }
    }

    private static void rect(int x, int y, int w, int h, int rgb) {
        glScissor(x, HEIGHT - y - h, w, h);
        glClearColor((rgb >> 16) / 255f, ((rgb >> 8) & 255) / 255f, (rgb & 255) / 255f, 1f);
        glClear(GL_COLOR_BUFFER_BIT);
    }

    static void verifyFrame(ByteBuffer rgba, Simulation.Trace trace) throws IOException {
        int x = 160 + 32 * trace.state().x();
        expect(rgba, trace.tick(), 6, 6, SKY);
        expect(rgba, trace.tick(), 6, 174, DECK);
        expect(rgba, trace.tick(), x, 89, SHELL);
        expect(rgba, trace.tick(), x + 6, 99, CYAN);
        expect(rgba, trace.tick(), x + 22, 112, trace.state().attackTicks() > 0 ? BLADE : HORIZON);
    }

    private static void expect(ByteBuffer rgba, long tick, int x, int y, int expected) throws IOException {
        // glReadPixels returns rows bottom first, with R as the first byte of each pixel.
        int index = ((HEIGHT - 1 - y) * WIDTH + x) * 4;
        int actual = rgba.getInt(index) >>> 8;
        if (actual != expected) {
            throw new IOException("틱 %d 픽셀 (%d, %d) 불일치, 기대 #%06X, 실제 #%06X"
                    .formatted(tick, x, y, expected, actual));
        }
    }

    @Override
    public void close() {
        glDeleteFramebuffers(frame);
        glDeleteRenderbuffers(color);
    }
}
