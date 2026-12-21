// --- FILE: frontend/src/components/chessboard/hooks/__tests__/useSideTabs.test.ts ---
// The board's right-column tabs (task 48.13, step 6): a tab that disappears falls back to the moves and is forgotten,
// the coach tab opens on a warning and closes back once answered (unless the player opened it), unread chat.

import {act, renderHook} from '@testing-library/react';
import {describe, expect, it} from 'vitest';
import {useSideTabs, availableSideTabs, xrayAllowed} from '../useSideTabs';
import type {SideTab} from '../useSideTabs';

type Props = {available: SideTab[]; warning: boolean; chat: number};
const setup = (initial: Props) =>
    renderHook((p: Props) => useSideTabs(p.available, p.warning, p.chat), {initialProps: initial});

describe('useSideTabs', () => {
    it('a tab that disappears shows the moves and does not come back by itself', () => {
        const hook = setup({available: ['moves', 'xray'], warning: false, chat: 0});
        act(() => hook.result.current.selectTab('xray'));
        expect(hook.result.current.shownTab).toBe('xray');
        hook.rerender({available: ['moves'], warning: false, chat: 0});
        expect(hook.result.current.shownTab).toBe('moves');
        hook.rerender({available: ['moves', 'xray'], warning: false, chat: 0});
        expect(hook.result.current.shownTab).toBe('moves');
    });

    it('a coach warning opens the coach, the answer goes back to the moves', () => {
        const hook = setup({available: ['moves', 'coach'], warning: false, chat: 0});
        hook.rerender({available: ['moves', 'coach'], warning: true, chat: 0});
        expect(hook.result.current.shownTab).toBe('coach');
        hook.rerender({available: ['moves', 'coach'], warning: false, chat: 0});
        expect(hook.result.current.shownTab).toBe('moves');
    });

    it('a coach tab the player opened stays open after the answer', () => {
        const hook = setup({available: ['moves', 'coach'], warning: false, chat: 0});
        act(() => hook.result.current.selectTab('coach'));
        hook.rerender({available: ['moves', 'coach'], warning: true, chat: 0});
        hook.rerender({available: ['moves', 'coach'], warning: false, chat: 0});
        expect(hook.result.current.shownTab).toBe('coach');
    });

    it('chat messages count as unread while the chat is closed and are seen when it opens', () => {
        const hook = setup({available: ['moves', 'chat'], warning: false, chat: 0});
        hook.rerender({available: ['moves', 'chat'], warning: false, chat: 3});
        expect(hook.result.current.chatUnread).toBe(3);
        act(() => hook.result.current.selectTab('chat'));
        expect(hook.result.current.chatUnread).toBe(0);
        hook.rerender({available: ['moves', 'chat'], warning: false, chat: 4});
        expect(hook.result.current.chatUnread).toBe(0);
        act(() => hook.result.current.selectTab('moves'));
        hook.rerender({available: ['moves', 'chat'], warning: false, chat: 6});
        expect(hook.result.current.chatUnread).toBe(2);
    });
});

describe('availableSideTabs and xrayAllowed (step 31)', () => {
    const free = {gameId: null, spectating: false, botGame: false, countedBotGame: false, coachOn: false};

    it('the free board: moves, coach and x-ray', () => {
        expect(availableSideTabs(free)).toEqual(['moves', 'coach', 'xray']);
    });

    it("one's own game against a human: moves and chat, no coach or x-ray", () => {
        expect(availableSideTabs({...free, gameId: 7})).toEqual(['moves', 'chat']);
    });

    it('a spectator: moves and x-ray (the chat is outside the tabs)', () => {
        expect(availableSideTabs({...free, gameId: 7, spectating: true})).toEqual(['moves', 'xray']);
    });

    it('a casual bot game has the x-ray only with the coach on; a counted one never', () => {
        expect(xrayAllowed({...free, botGame: true})).toBe(false);
        expect(xrayAllowed({...free, botGame: true, coachOn: true})).toBe(true);
        expect(xrayAllowed({...free, botGame: true, coachOn: true, countedBotGame: true})).toBe(false);
        expect(availableSideTabs({...free, botGame: true, coachOn: true, countedBotGame: true})).toEqual(['moves', 'coach']);
    });
});
