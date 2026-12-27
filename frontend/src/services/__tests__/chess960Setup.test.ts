// --- FILE: frontend/src/services/__tests__/chess960Setup.test.ts ---
// The setup number a player types for a Chess960 bot game (services/chess960.newSetupPath, task 48.35): a number the
// server knows (0-959) asks for that setup; an empty, fractional or out-of-range entry asks for a random one.

import {describe, expect, it} from 'vitest';
import {newSetupPath} from '../chess960';

describe('newSetupPath', () => {
    it('a known number asks for that setup', () => {
        expect(newSetupPath('0')).toBe('/new?number=0');
        expect(newSetupPath(' 518 ')).toBe('/new?number=518');
        expect(newSetupPath('959')).toBe('/new?number=959');
    });

    it('anything else asks for a random setup', () => {
        for (const typed of ['', '   ', '960', '-1', '3.5', 'abc']) expect(newSetupPath(typed)).toBe('/new');
    });
});
