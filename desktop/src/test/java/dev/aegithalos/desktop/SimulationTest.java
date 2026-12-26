package dev.aegithalos.desktop;

import org.junit.jupiter.api.Test;

import java.util.List;

import static dev.aegithalos.desktop.Simulation.Input.*;
import static org.junit.jupiter.api.Assertions.assertEquals;

class SimulationTest {
    @Test
    void movementStopsAtBothEdgesWithoutReportingSpuriousCoverage() {
        Simulation simulation = new Simulation();
        long tick = 0;
        for (int x : new int[]{-1, -2, -3, -4, -4}) {
            var trace = simulation.step(LEFT);
            assertEquals(tick, trace.tick());
            assertEquals(new Simulation.State(x, 0), trace.state());
            assertEquals(tick == 4 ? List.of() : List.of("move"), trace.coverage());
            assertEquals(List.of(), trace.events());
            tick++;
        }
        for (int x = -3; x <= 4; x++) {
            var trace = simulation.step(RIGHT);
            assertEquals(new Simulation.State(x, 0), trace.state());
            assertEquals(List.of("move"), trace.coverage());
        }
        var blocked = simulation.step(RIGHT);
        assertEquals(4, blocked.state().x());
        assertEquals(List.of(), blocked.coverage());
    }

    @Test
    void attackCannotRestartOnItsExpiryTick() {
        Simulation simulation = new Simulation();
        var start = simulation.step(ATTACK);
        var moving = simulation.step(RIGHT);
        var expired = simulation.step(ATTACK);
        var next = simulation.step(ATTACK);
        assertEquals(new Simulation.Trace(0, ATTACK, new Simulation.State(0, 2),
                List.of("ATTACK"), List.of("attack")), start);
        assertEquals(new Simulation.Trace(1, RIGHT, new Simulation.State(1, 1),
                List.of(), List.of("move")), moving);
        assertEquals(new Simulation.Trace(2, ATTACK, new Simulation.State(1, 0),
                List.of("ATTACK_END"), List.of()), expired);
        assertEquals(new Simulation.Trace(3, ATTACK, new Simulation.State(1, 2),
                List.of("ATTACK"), List.of("attack")), next);
    }
}
