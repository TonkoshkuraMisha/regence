// The arena around the player's own arena game (useArenaGameView.ts, task 48.13 step 18): the panel only for the
// player's own game, places reset with a new game, and the automatic return only after the game this board showed running.

import {act, renderHook} from '@testing-library/react';
import {describe, expect, it} from 'vitest';
import {arenaGameLive, arenaPanelShown, useArenaGameView, type ArenaGameInput} from '../useArenaGameView';

const OWN: ArenaGameInput = {arenaId: 42, gameId: 7, finished: false, spectating: false};

describe('arenaPanelShown / arenaGameLive', () => {
    it('shows the panel for the own arena game, running or over, never for a spectator or outside an arena', () => {
        expect(arenaPanelShown(OWN)).toBe(true);
        expect(arenaPanelShown({...OWN, finished: true})).toBe(true);
        expect(arenaPanelShown({...OWN, spectating: true})).toBe(false);
        expect(arenaPanelShown({...OWN, arenaId: null})).toBe(false);
        expect(arenaPanelShown({...OWN, gameId: null})).toBe(false);
        expect(arenaGameLive(OWN)).toBe(true);
        expect(arenaGameLive({...OWN, finished: true})).toBe(false);
    });
});

describe('useArenaGameView', () => {
    it('reads places while the panel is shown and drops them with a new game', () => {
        const {result, rerender} = renderHook((input: ArenaGameInput) => useArenaGameView(input), {initialProps: OWN});
        act(() => result.current.onPlaces({alice: 3, bob: null}));
        expect(result.current.placeOf('alice')).toBe(3);
        expect(result.current.placeOf('carol')).toBeNull();
        rerender({...OWN, gameId: 8});
        expect(result.current.placeOf('alice')).toBeNull();
    });

    it('gives no places to a spectator', () => {
        const {result} = renderHook(() => useArenaGameView({...OWN, spectating: true}));
        act(() => result.current.onPlaces({alice: 3}));
        expect(result.current.panelShown).toBe(false);
        expect(result.current.placeOf('alice')).toBeNull();
    });

    it('returns to the arena by itself only after the game it showed running', () => {
        const {result, rerender} = renderHook((input: ArenaGameInput) => useArenaGameView(input), {initialProps: OWN});
        rerender({...OWN, finished: true});
        expect(result.current.autoReturn).toBe(true);

        const opened = renderHook(() => useArenaGameView({...OWN, gameId: 9, finished: true}));
        expect(opened.result.current.autoReturn).toBe(false);
    });
});
