// The session score (useSessionScore.ts, task 48.13 step 17): a result counts by the player's colour of the moment it
// ends; a cancelled game counts for nothing; the pure step addOutcome does not touch the other fields.

import {act, renderHook} from '@testing-library/react';
import {describe, expect, it} from 'vitest';
import {EMPTY_SESSION_SCORE, addOutcome, useSessionScore} from '../useSessionScore';

describe('addOutcome', () => {
    it('adds one to the outcome\'s field and leaves a cancelled game out', () => {
        expect(addOutcome(EMPTY_SESSION_SCORE, 'win')).toEqual({wins: 1, losses: 0, draws: 0});
        expect(addOutcome({wins: 2, losses: 1, draws: 0}, 'draw')).toEqual({wins: 2, losses: 1, draws: 1});
        expect(addOutcome({wins: 2, losses: 1, draws: 0}, 'loss')).toEqual({wins: 2, losses: 2, draws: 0});
        const same = {wins: 1, losses: 0, draws: 0};
        expect(addOutcome(same, 'none')).toBe(same);
    });
});

describe('useSessionScore', () => {
    it('counts each result by the colour in the ref when the game ends', () => {
        const colour: {current: 'white' | 'black'} = {current: 'white'};
        const {result} = renderHook(() => useSessionScore(colour));
        act(() => result.current.updateSessionStats('1-0'));
        colour.current = 'black';
        act(() => result.current.updateSessionStats('1-0'));
        act(() => result.current.updateSessionStats('1/2-1/2'));
        act(() => result.current.updateSessionStats('*'));
        expect(result.current.sessionStats).toEqual({wins: 1, losses: 1, draws: 1});
    });
});
