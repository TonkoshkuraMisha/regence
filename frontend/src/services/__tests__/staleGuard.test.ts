// The late-answer guard (task 45.10): an answer is kept only while its request's epoch is still the screen's current one.

import {describe, expect, it} from 'vitest';
import {StaleResponse, createRequestEpoch, isStale} from '../staleGuard';

describe('staleGuard', () => {
    it('keeps an answer of the current subject and drops one of a subject the screen has left', () => {
        const epoch = createRequestEpoch();
        const first = epoch.advance();
        expect(epoch.keep(first, 'puzzle 7')).toBe('puzzle 7');
        const started = epoch.current();
        epoch.advance();                                   // the player went on to the next puzzle
        expect(() => epoch.keep(started, 'late answer for 7')).toThrow(StaleResponse);
        try {
            epoch.keep(started, null);
        } catch (err) {
            expect(isStale(err)).toBe(true);
        }
        expect(isStale(new Error('network'))).toBe(false);
    });
});
