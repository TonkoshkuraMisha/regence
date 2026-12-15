// --- FILE: frontend/src/services/countdown.ts ---
// A countdown on screen counted from its deadline (task 45.19). Counting ticks ("one second less each second") drifts:
// a hidden tab slows its timers down to once a minute, so a timed puzzle run showed more time than the server gives. Each
// tick reads the clock instead. Used by the timed puzzle run and the generated drills; the end itself is the server's.
// The clock is the monotonic one (countdownNow, task 39.71), as for the game clocks: a change of the system time (NTP, a
// manual change) during a run no longer adds or takes seconds from what the screen shows.

/** How often a countdown redraws, ms: under a second, so the shown second never lags behind the real one. */
export const COUNTDOWN_TICK_MS = 250;

/** The clock a countdown is measured on: monotonic milliseconds (performance.now), never the wall-clock time. */
export function countdownNow(): number {
    return performance.now();
}

/** Whole seconds left until the deadline (countdownNow ms), never below zero; now is injectable for tests. */
export function secondsUntil(deadline: number, now: number = countdownNow()): number {
    return Math.max(0, Math.ceil((deadline - now) / 1000));
}
