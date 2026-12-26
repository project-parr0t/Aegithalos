package dev.aegithalos.desktop;

import org.lwjgl.opengl.GL;

import java.io.IOException;

import static org.lwjgl.glfw.GLFW.*;
import static org.lwjgl.opengl.GL30C.*;
import static org.lwjgl.system.MemoryUtil.NULL;

final class ReplayWindow implements AutoCloseable {
    private static final double TICK_SECONDS = 0.125;
    private final long handle;
    private final int[] width = new int[1];
    private final int[] height = new int[1];
    private boolean visible;

    private ReplayWindow(long handle, boolean visible) {
        this.handle = handle;
        this.visible = visible;
    }

    static ReplayWindow open(boolean visible) throws IOException {
        if (!glfwInit()) {
            throw new IOException("GLFW 초기화 실패, 오류 코드 " + glfwGetError(null));
        }
        try {
            glfwDefaultWindowHints();
            glfwWindowHint(GLFW_CONTEXT_VERSION_MAJOR, 3);
            glfwWindowHint(GLFW_CONTEXT_VERSION_MINOR, 2);
            glfwWindowHint(GLFW_OPENGL_PROFILE, GLFW_OPENGL_CORE_PROFILE);
            glfwWindowHint(GLFW_OPENGL_FORWARD_COMPAT, GLFW_TRUE);
            glfwWindowHint(GLFW_RESIZABLE, GLFW_FALSE);
            glfwWindowHint(GLFW_VISIBLE, visible ? GLFW_TRUE : GLFW_FALSE);
            long handle = glfwCreateWindow(Scene.WIDTH * 3, Scene.HEIGHT * 3, "Aegithalos", NULL, NULL);
            if (handle == NULL) {
                throw new IOException("GLFW 창 생성 실패, 오류 코드 " + glfwGetError(null));
            }
            glfwMakeContextCurrent(handle);
            if (glfwGetCurrentContext() != handle) {
                throw new IOException("OpenGL 컨텍스트 연결 실패, 오류 코드 " + glfwGetError(null));
            }
            GL.createCapabilities();
            return new ReplayWindow(handle, visible);
        } catch (IOException | RuntimeException | LinkageError e) {
            glfwTerminate();
            throw new IOException("OpenGL 창을 열 수 없습니다.", e);
        }
    }

    void present() throws IOException {
        glfwPollEvents();
        if (!visible) {
            return;
        }
        glfwGetFramebufferSize(handle, width, height);
        if (width[0] > 0 && height[0] > 0) {
            // Keep the scene bound for reading. Both blit rectangles start at the bottom left.
            glBindFramebuffer(GL_DRAW_FRAMEBUFFER, 0);
            glBlitFramebuffer(0, 0, Scene.WIDTH, Scene.HEIGHT,
                    0, 0, width[0], height[0], GL_COLOR_BUFFER_BIT, GL_NEAREST);
            glfwSwapBuffers(handle);
            int glError = glGetError();
            int windowError = glfwGetError(null);
            if (glError != GL_NO_ERROR || windowError != GLFW_NO_ERROR) {
                throw new IOException("화면 표시 실패 (GL " + glError + ", GLFW " + windowError + ")");
            }
        }
        waitWhileVisible(TICK_SECONDS);
    }

    void waitWhileVisible(double seconds) {
        double deadline = glfwGetTime() + seconds;
        while (visible) {
            if (glfwWindowShouldClose(handle)) {
                glfwHideWindow(handle);
                visible = false;
                return;
            }
            double remaining = deadline - glfwGetTime();
            if (remaining <= 0) {
                return;
            }
            glfwWaitEventsTimeout(remaining);
        }
    }

    @Override
    public void close() {
        GL.setCapabilities(null);
        glfwMakeContextCurrent(NULL);
        glfwDestroyWindow(handle);
        glfwTerminate();
    }
}
