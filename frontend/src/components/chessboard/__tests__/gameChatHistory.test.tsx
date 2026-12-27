// The game chat survives a reload (task 44.8, owner report of 08.12.2026: in a rated game the page reloaded after move
// 20-30 and the whole dialogue was gone). A player who opens a game asks for chat_history; the answer is merged with what
// arrived live - each message once, in time order.

import {describe, expect, it} from 'vitest';
import {appendChat, chatHistoryFrom, mergeChat} from '../gameChat';

const HELLO = {sender: 'alice', text: 'hello', timestamp: 10};
const LUCK = {sender: 'bob', text: '', preset: 'good_luck' as const, timestamp: 20};
const LATE = {sender: 'alice', text: 'still here', timestamp: 30};

describe('the game chat after a reload', () => {
    it('the history is merged with live messages: once each, in time order', () => {
        expect(chatHistoryFrom({messages: [HELLO, LUCK, {text: 'no sender'}]})).toEqual([HELLO, LUCK]);
        expect(mergeChat([LATE, HELLO], [HELLO, LUCK])).toEqual([HELLO, LUCK, LATE]);
        expect(mergeChat([], [])).toEqual([]);
    });

    it('a live message the history already holds is kept once (task 39.59); the board\'s path is in useGameSocket.test', () => {
        expect(mergeChat([LATE], [HELLO, LATE])).toEqual([HELLO, LATE]);
        expect(appendChat([HELLO], HELLO)).toEqual([HELLO]);
        expect(appendChat([HELLO, LATE], {...LATE, timestamp: 31})).toHaveLength(3);
    });
});
