// The tournament game start of the board (task 48.13, step 20): the route intent is taken once and only by a free board,
// the game starts only after the board's time control became the tournament's, and the tournament stays linked to the
// board (also when a resumed bot game restores the link).

import {act, renderHook} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import type {TournamentGameStart} from '../../../../services/tournaments';
import {tournamentControlApplied, useTournamentGameStart, type TournamentGameStartOptions} from '../useTournamentGameStart';

const GAME: TournamentGameStart = {
    tournamentId: 7, gameId: 41, color: 'black', baseTimeMs: 180000, incrementMs: 2000, botId: 'morphy', custom: null,
};

function setup(initial: Partial<TournamentGameStartOptions> = {}) {
    const calls = {applyControl: vi.fn(), start: vi.fn(), takeIntent: vi.fn()};
    const base: TournamentGameStartOptions = {
        intent: null, boardFree: true, baseMinutes: 5, incSeconds: 3, ...calls, ...initial,
    };
    const view = renderHook((props: TournamentGameStartOptions) => useTournamentGameStart(props), {initialProps: base});
    return {...view, calls, base};
}

describe('tournamentControlApplied', () => {
    it('compares minutes and seconds with the game as whole milliseconds', () => {
        expect(tournamentControlApplied(GAME, 3, 2)).toBe(true);
        expect(tournamentControlApplied(GAME, 180000 / 60000, 2000 / 1000)).toBe(true);
        expect(tournamentControlApplied(GAME, 3, 3)).toBe(false);
        expect(tournamentControlApplied(GAME, 5, 2)).toBe(false);
    });
});

describe('useTournamentGameStart', () => {
    it('sets the time control, clears the intent and starts the game once the control is applied', () => {
        const {result, rerender, calls, base} = setup();
        rerender({...base, intent: GAME});
        expect(calls.applyControl).toHaveBeenCalledWith(3, 2);
        expect(calls.takeIntent).toHaveBeenCalledTimes(1);
        expect(calls.start).not.toHaveBeenCalled();               // the board still shows 5+3
        expect(result.current.tournamentId).toBeNull();

        rerender({...base, intent: GAME, baseMinutes: 3, incSeconds: 2});
        expect(calls.start).toHaveBeenCalledTimes(1);
        expect(calls.start).toHaveBeenCalledWith(GAME);
        expect([result.current.tournamentId, result.current.tournamentGameId]).toEqual([7, 41]);

        rerender({...base, intent: GAME, baseMinutes: 3, incSeconds: 2, boardFree: false});
        expect(calls.start).toHaveBeenCalledTimes(1);             // started once, not on every render
    });

    it('a board with a game in progress ignores the intent', () => {
        const {rerender, calls, base} = setup({boardFree: false});
        rerender({...base, boardFree: false, intent: GAME, baseMinutes: 3, incSeconds: 2});
        expect(calls.applyControl).not.toHaveBeenCalled();
        expect(calls.takeIntent).not.toHaveBeenCalled();
        expect(calls.start).not.toHaveBeenCalled();
    });

    it('a resumed bot game restores the link', () => {
        const {result} = setup();
        act(() => result.current.setLink(9, 55));
        expect([result.current.tournamentId, result.current.tournamentGameId]).toEqual([9, 55]);
    });
});
