// --- FILE: frontend/src/services/__tests__/countdown.test.ts ---
// A countdown counted from its deadline (task 45.19): whole seconds rounded up, never below zero, and right however
// rarely it is asked - the case of a hidden tab whose timers fire once a minute.

import {describe, expect, it} from 'vitest';
import {secondsUntil} from '../countdown';

describe('secondsUntil', () => {
    it('counts whole seconds up to the deadline and stops at zero', () => {
        const deadline = 1_000_000 + 60_000;
        expect(secondsUntil(deadline, 1_000_000)).toBe(60);
        expect(secondsUntil(deadline, 1_000_001)).toBe(60);       // 59.999 s left still shows 60
        expect(secondsUntil(deadline, 1_000_000 + 59_001)).toBe(1);
        expect(secondsUntil(deadline, deadline)).toBe(0);
        expect(secondsUntil(deadline, deadline + 5_000)).toBe(0);
    });

    it('a timer that fired once in a minute still shows the real time left (a ticking count would show 59)', () => {
        const start = 2_000_000;
        expect(secondsUntil(start + 60_000, start + 60_000 - 15_000)).toBe(15);
    });
});
