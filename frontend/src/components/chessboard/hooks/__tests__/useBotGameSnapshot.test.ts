// The bot game snapshot hook (task 48.13, step 13): the tab that owns the snapshot writes it while its game is live,
// clears it and gives it back when the game ends, saves it on leaving; a board that opens free resumes the player's
// game, unless another tab plays it. Web Locks are the test stand-in of test/fakeLocks.ts, one lock manager per tab.

import {act, renderHook, waitFor} from '@testing-library/react';
import {createElement, StrictMode, type ReactNode} from 'react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {loadBotGameSnapshot, saveBotGameSnapshot} from '../../../../services/botGameSnapshot';
import {claimBotGame} from '../../../../services/botGameTabs';
import {asLocks, FakeLocks} from '../../../../test/fakeLocks';
import {useBotGameSnapshot, type BotGameRecord, type BotGameSnapshotOptions} from '../useBotGameSnapshot';

const RECORD: BotGameRecord = {
    username: 'TestPlayer', botId: 'philidor', custom: null, color: 'white', pgn: '1. e4 e5',
    whiteTimeMs: 200000, blackTimeMs: 250000, baseMinutes: 5, incrementSeconds: 0, odds: null,
    ladder: false, tournamentGameId: null, tournamentId: null, paused: false,
};

let locks: FakeLocks;
beforeEach(() => {
    localStorage.clear();
    locks = new FakeLocks();
    Object.defineProperty(navigator, 'locks', {value: locks, configurable: true});
});
afterEach(() => {
    delete (navigator as unknown as {locks?: unknown}).locks;
});

function options(overrides: Partial<BotGameSnapshotOptions> = {}): BotGameSnapshotOptions {
    return {
        live: false, bot: null, position: null, paused: false, record: () => null,
        resumeFor: null, onResume: () => true, onOtherTab: () => undefined, ...overrides,
    };
}

/** Whether another tab of this browser could take the snapshot now (and gives it straight back). */
async function freeForAnotherTab(): Promise<boolean> {
    const release = await claimBotGame(asLocks(locks.tab()));
    release?.();
    return release !== null;
}

describe('useBotGameSnapshot', () => {
    it('a live game in the owner tab is written at once and again after every move', async () => {
        let pgn = '1. e4 e5';
        const {rerender} = renderHook((props: BotGameSnapshotOptions) => useBotGameSnapshot(props), {
            initialProps: options({live: true, bot: 'philidor', position: 1, record: () => ({...RECORD, pgn})}),
        });
        await waitFor(() => expect(loadBotGameSnapshot('TestPlayer')?.pgn).toBe('1. e4 e5'));
        pgn = '1. e4 e5 2. Nf3';
        rerender(options({live: true, bot: 'philidor', position: 2, record: () => ({...RECORD, pgn})}));
        expect(loadBotGameSnapshot('TestPlayer')?.pgn).toBe('1. e4 e5 2. Nf3');
        expect(await freeForAnotherTab()).toBe(false);   // this tab owns it
    });

    it('a tab that plays its own game while another tab owns the snapshot leaves that snapshot alone', async () => {
        saveBotGameSnapshot(RECORD);
        const otherTab = await claimBotGame(asLocks(locks.tab()));
        try {
            const record = vi.fn(() => ({...RECORD, pgn: '1. d4'}));
            renderHook(() => useBotGameSnapshot(options({live: true, bot: 'morphy', position: 1, record})));
            await act(async () => {
                await new Promise((resolve) => setTimeout(resolve, 0));
            });
            window.dispatchEvent(new Event('pagehide'));
            expect(record).not.toHaveBeenCalled();
            expect(loadBotGameSnapshot('TestPlayer')?.pgn).toBe('1. e4 e5');
        } finally {
            otherTab?.();
        }
    });

    it('the end of the game clears the snapshot and gives it back', async () => {
        const record = () => RECORD;
        const {rerender} = renderHook((props: BotGameSnapshotOptions) => useBotGameSnapshot(props), {
            initialProps: options({live: true, bot: 'philidor', position: 1, record}),
        });
        await waitFor(() => expect(loadBotGameSnapshot('TestPlayer')).not.toBeNull());
        rerender(options({live: false, bot: 'philidor', position: 1, record}));
        expect(loadBotGameSnapshot('TestPlayer')).toBeNull();
        await waitFor(async () => expect(await freeForAnotherTab()).toBe(true));
    });

    it('closing the page writes the position at that moment; leaving the board also gives the snapshot back', async () => {
        let pgn = '1. e4';
        const {unmount} = renderHook(() => useBotGameSnapshot(options({
            live: true, bot: 'philidor', position: 1, record: () => ({...RECORD, pgn}),
        })));
        await waitFor(() => expect(loadBotGameSnapshot('TestPlayer')?.pgn).toBe('1. e4'));
        pgn = '1. e4 c5';   // a clock tick or a move that has not re-rendered the hook yet
        window.dispatchEvent(new Event('pagehide'));
        expect(loadBotGameSnapshot('TestPlayer')?.pgn).toBe('1. e4 c5');
        pgn = '1. e4 c5 2. Nf3';
        unmount();
        expect(loadBotGameSnapshot('TestPlayer')?.pgn).toBe('1. e4 c5 2. Nf3');
        await waitFor(async () => expect(await freeForAnotherTab()).toBe(true));
    });

    it("a board that opens free resumes the player's snapshot and then owns it", async () => {
        saveBotGameSnapshot(RECORD);
        const onResume = vi.fn(() => true);
        const {rerender} = renderHook((props: BotGameSnapshotOptions) => useBotGameSnapshot(props), {
            initialProps: options({resumeFor: 'TestPlayer', onResume}),
        });
        await waitFor(() => expect(onResume).toHaveBeenCalledTimes(1));
        expect(onResume.mock.calls[0]).toEqual([expect.objectContaining({pgn: '1. e4 e5', botId: 'philidor'})]);
        // The resumed game is on the board now: the board is no longer free and the game is live.
        rerender(options({live: true, bot: 'philidor', position: 1, record: () => RECORD, onResume}));
        expect(await freeForAnotherTab()).toBe(false);
        expect(onResume).toHaveBeenCalledTimes(1);   // resumed once
    });

    it('the same game open in another tab goes on there only', async () => {
        saveBotGameSnapshot(RECORD);
        const otherTab = await claimBotGame(asLocks(locks.tab()));
        try {
            const onResume = vi.fn(() => true);
            const onOtherTab = vi.fn();
            renderHook(() => useBotGameSnapshot(options({resumeFor: 'TestPlayer', onResume, onOtherTab})));
            await waitFor(() => expect(onOtherTab).toHaveBeenCalledTimes(1));
            expect(onResume).not.toHaveBeenCalled();
            expect(loadBotGameSnapshot('TestPlayer')).not.toBeNull();   // not cleared
        } finally {
            otherTab?.();
        }
    });

    it('a damaged snapshot is not kept: the lock goes back at once', async () => {
        saveBotGameSnapshot(RECORD);
        const onResume = vi.fn(() => false);
        renderHook(() => useBotGameSnapshot(options({resumeFor: 'TestPlayer', onResume})));
        await waitFor(() => expect(onResume).toHaveBeenCalledTimes(1));
        await waitFor(async () => expect(await freeForAnotherTab()).toBe(true));
    });

    it('no player or a board that is not free: nothing is resumed', async () => {
        saveBotGameSnapshot(RECORD);
        const onResume = vi.fn(() => true);
        renderHook(() => useBotGameSnapshot(options({resumeFor: null, onResume})));
        await act(async () => {
            await new Promise((resolve) => setTimeout(resolve, 0));
        });
        expect(onResume).not.toHaveBeenCalled();
        expect(await freeForAnotherTab()).toBe(true);
    });

    it('a resume overtaken by another start before the answer gives the lock back and applies nothing', async () => {
        saveBotGameSnapshot(RECORD);
        const onResume = vi.fn(() => true);
        const {rerender} = renderHook((props: BotGameSnapshotOptions) => useBotGameSnapshot(props), {
            initialProps: options({resumeFor: 'TestPlayer', onResume}),
        });
        // A PvP game starts on the board before the tab lock answers: the board is not free and no bot game is live.
        rerender(options({resumeFor: null, onResume}));
        await act(async () => {
            await new Promise((resolve) => setTimeout(resolve, 0));
        });
        expect(onResume).not.toHaveBeenCalled();
        await waitFor(async () => expect(await freeForAnotherTab()).toBe(true));
        expect(loadBotGameSnapshot('TestPlayer')).not.toBeNull();   // the game stays for later
    });

    it("StrictMode's double effect resumes the game once, here, not 'open in another tab'", async () => {
        saveBotGameSnapshot(RECORD);
        const onResume = vi.fn(() => true);
        const onOtherTab = vi.fn();
        renderHook(() => useBotGameSnapshot(options({resumeFor: 'TestPlayer', onResume, onOtherTab})), {
            wrapper: ({children}: {children: ReactNode}) => createElement(StrictMode, null, children),
        });
        await waitFor(() => expect(onResume).toHaveBeenCalledTimes(1));
        expect(onOtherTab).not.toHaveBeenCalled();
    });

    it('leaving the board before the lock answers gives the late lock back', async () => {
        const {unmount} = renderHook(() => useBotGameSnapshot(options({
            live: true, bot: 'philidor', position: 1, record: () => RECORD,
        })));
        unmount();   // before claimBotGame has answered
        await act(async () => {
            await new Promise((resolve) => setTimeout(resolve, 0));
        });
        await waitFor(async () => expect(await freeForAnotherTab()).toBe(true));
        expect(loadBotGameSnapshot('TestPlayer')).toBeNull();   // nothing written without ownership
    });

    it('a game that ends before the lock answers is not written and the lock goes back', async () => {
        const record = () => RECORD;
        const {rerender} = renderHook((props: BotGameSnapshotOptions) => useBotGameSnapshot(props), {
            initialProps: options({live: true, bot: 'philidor', position: 1, record}),
        });
        rerender(options({live: false, bot: 'philidor', position: 1, record}));   // aborted at once
        await act(async () => {
            await new Promise((resolve) => setTimeout(resolve, 0));
        });
        expect(loadBotGameSnapshot('TestPlayer')).toBeNull();
        await waitFor(async () => expect(await freeForAnotherTab()).toBe(true));
    });
});
