// A control in minutes and seconds as the server's whole milliseconds (task 48.13, step 49), and the category it falls in
// by the server's rule (base + 40 x increment).

import {describe, expect, it} from 'vitest';
import {controlFields, controlMs, timeControlCategory} from '../timeControls';

describe('controlMs', () => {
    it('minutes and seconds become whole milliseconds', () => {
        expect(controlMs(5, 3)).toEqual({baseMs: 300_000, incrementMs: 3000});
        expect(controlMs(0.5, 0)).toEqual({baseMs: 30_000, incrementMs: 0});
    });

    it('a fraction that is not a whole millisecond is rounded', () => {
        expect(controlMs(1 / 3, 0.0005).baseMs).toBe(20_000);
        expect(controlMs(1 / 3, 0.0005).incrementMs).toBe(1);
    });

    it('feeds the category rule', () => {
        const {baseMs, incrementMs} = controlMs(3, 2);
        expect(timeControlCategory(baseMs, incrementMs)).toBe('blitz');
        const bullet = controlMs(1, 0);
        expect(timeControlCategory(bullet.baseMs, bullet.incrementMs)).toBe('bullet');
    });
});

describe('controlFields (48.13 step 75)', () => {
    it("is controlMs under the server's request field names", () => {
        expect(controlFields(3, 2)).toEqual({base_time_ms: 180_000, increment_ms: 2000});
        expect(controlFields(0.5, 0)).toEqual({base_time_ms: 30_000, increment_ms: 0});
    });
});
