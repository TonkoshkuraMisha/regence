// --- FILE: frontend/src/components/chessboard/hooks/__tests__/useBlindfoldGame.test.ts ---
// Blindfold play on the board (task 48.13, step 11): turned on once at an unrated game's start (not for a rated one, not
// after the first moves), and a finished friendly game against a human is marked in the archive once.

import {renderHook, waitFor} from '@testing-library/react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {armBlindfold, getBlindfold, stopBlindfold} from '../../../../config/blindfold';
import {setToken} from '../../../../services/authToken';
import {useBlindfoldGame} from '../useBlindfoldGame';
import type {BlindfoldGame} from '../useBlindfoldGame';

const idle: BlindfoldGame = {liveGame: false, moves: 0, unrated: true, finishedFriendlyGameId: null};

let fetchMock: ReturnType<typeof vi.fn>;
beforeEach(() => {
    armBlindfold(2);
    stopBlindfold();
    setToken('jwt');
    fetchMock = vi.fn(async () => ({ok: true, status: 200, json: async () => ({})} as Response));
    vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
    armBlindfold(0);
    stopBlindfold();
    setToken(null);
    vi.unstubAllGlobals();
    localStorage.clear();
});

describe('useBlindfoldGame', () => {
    it('an unrated game turns the armed level on at its start', () => {
        const hook = renderHook((p: BlindfoldGame) => useBlindfoldGame(p), {initialProps: idle});
        hook.rerender({...idle, liveGame: true, moves: 0});
        expect(getBlindfold().level).toBe(2);
    });

    it('a rated game stays ordinary, and a game joined after its first moves is not turned on', () => {
        const hook = renderHook((p: BlindfoldGame) => useBlindfoldGame(p), {initialProps: idle});
        hook.rerender({...idle, liveGame: true, unrated: false});
        expect(getBlindfold().level).toBe(0);
        hook.rerender(idle);
        hook.rerender({...idle, liveGame: true, moves: 5});
        expect(getBlindfold().level).toBe(0);
    });

    it('a finished friendly game is marked once with the level and the peeks', async () => {
        const hook = renderHook((p: BlindfoldGame) => useBlindfoldGame(p), {initialProps: idle});
        hook.rerender({...idle, liveGame: true});
        hook.rerender({...idle, finishedFriendlyGameId: 42});
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
        const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
        expect(url).toMatch(/\/profile\/games\/42\/blindfold$/);
        expect(JSON.parse(String(init.body))).toEqual({level: 2, peeks: 0});
        hook.rerender({...idle, finishedFriendlyGameId: 42});
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });

    it('nothing is marked when blindfold was off', () => {
        const hook = renderHook((p: BlindfoldGame) => useBlindfoldGame(p), {initialProps: idle});
        hook.rerender({...idle, finishedFriendlyGameId: 42});
        expect(fetchMock).not.toHaveBeenCalled();
    });
});
