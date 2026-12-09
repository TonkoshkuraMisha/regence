// The game chat survives a reload (task 44.8, owner report of 08.12.2026: in a rated game the page reloaded after move
// 20-30 and the whole dialogue was gone). A player who opens a game asks for chat_history; the answer is merged with what
// arrived live - each message once, in time order.

import {act, renderHook} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {appendChat, chatHistoryFrom, mergeChat, useGameChat} from '../gameChat';
import {gameSocket} from '../../../services/gameSocket';

afterEach(() => vi.restoreAllMocks());

const HELLO = {sender: 'alice', text: 'hello', timestamp: 10};
const LUCK = {sender: 'bob', text: '', preset: 'good_luck' as const, timestamp: 20};
const LATE = {sender: 'alice', text: 'still here', timestamp: 30};

describe('the game chat after a reload', () => {
    it('the history is merged with live messages: once each, in time order', () => {
        expect(chatHistoryFrom({messages: [HELLO, LUCK, {text: 'no sender'}]})).toEqual([HELLO, LUCK]);
        expect(mergeChat([LATE, HELLO], [HELLO, LUCK])).toEqual([HELLO, LUCK, LATE]);
        expect(mergeChat([], [])).toEqual([]);
    });

    it('a page that opens a game asks for its chat so far and shows it', () => {
        const handlers: Record<string, (data: unknown) => void> = {};
        vi.spyOn(gameSocket, 'on').mockImplementation(((event: string, handler: (data: unknown) => void) => {
            handlers[event] = handler;
        }) as typeof gameSocket.on);
        vi.spyOn(gameSocket, 'off').mockImplementation((() => undefined) as typeof gameSocket.off);
        const send = vi.spyOn(gameSocket, 'send').mockImplementation(() => undefined);

        const {result} = renderHook(() => useGameChat(42));
        expect(send).toHaveBeenCalledWith('chat_history', {game_id: 42});
        act(() => handlers.chat_history({game_id: 42, messages: [HELLO, LUCK]}));
        expect(result.current.messages).toEqual([HELLO, LUCK]);
        act(() => handlers.chat_history({game_id: 7, messages: [LATE]}));     // another game's history: ignored
        expect(result.current.messages).toEqual([HELLO, LUCK]);
    });

    it('a live message the history already holds is not shown twice (task 39.59)', () => {
        const handlers: Record<string, (data: unknown) => void> = {};
        vi.spyOn(gameSocket, 'on').mockImplementation(((event: string, handler: (data: unknown) => void) => {
            handlers[event] = handler;
        }) as typeof gameSocket.on);
        vi.spyOn(gameSocket, 'off').mockImplementation((() => undefined) as typeof gameSocket.off);
        vi.spyOn(gameSocket, 'send').mockImplementation(() => undefined);

        const {result} = renderHook(() => useGameChat(42));
        // The server kept LATE, answered the history with it, and only then the live event of LATE reached this page.
        act(() => handlers.chat_history({game_id: 42, messages: [HELLO, LATE]}));
        act(() => handlers.chat_message({game_id: 42, ...LATE}));
        expect(result.current.messages).toEqual([HELLO, LATE]);
        // The same words said again are a new message (a new server stamp).
        act(() => handlers.chat_message({game_id: 42, ...LATE, timestamp: 31}));
        expect(result.current.messages).toHaveLength(3);
        expect(appendChat([HELLO], HELLO)).toEqual([HELLO]);
    });
});
