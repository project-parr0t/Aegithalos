package dev.aegithalos.desktop;

import java.util.List;

final class Simulation {
    enum Input { NONE, LEFT, RIGHT, ATTACK }

    record State(int x, int attackTicks) {}

    record Trace(long tick, Input input, State state, List<String> events, List<String> coverage) {}

    private long tick;
    private int x;
    private int attackTicks;

    Trace step(Input input) {
        int previousX = x;
        x = switch (input) {
            case LEFT -> Math.max(-4, x - 1);
            case RIGHT -> Math.min(4, x + 1);
            case NONE, ATTACK -> x;
        };

        List<String> coverage = x == previousX ? List.of() : List.of("move");
        List<String> events = List.of();
        if (attackTicks > 0) {
            attackTicks--;
            if (attackTicks == 0) {
                events = List.of("ATTACK_END");
            }
        } else if (input == Input.ATTACK) {
            attackTicks = 2;
            events = List.of("ATTACK");
            coverage = List.of("attack");
        }
        return new Trace(tick++, input, new State(x, attackTicks), events, coverage);
    }
}
