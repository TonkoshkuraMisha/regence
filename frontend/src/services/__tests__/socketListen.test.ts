// listenAll (task 48.13, step 86): every listener of the table is subscribed in the table's order, and the returned
// function unsubscribes exactly those listeners - the same functions, so the socket keeps no stale one.
import {describe, expect, it, vi} from 'vitest';

const calls: string[] = [];
vi.mock('../gameSocket', () => ({
    gameSocket: {
        on: vi.fn((event: string) => calls.push(`on ${event}`)),
        off: vi.fn((event: string) => calls.push(`off ${event}`)),
    },
}));

import {gameSocket} from '../gameSocket';
import {listenAll} from '../socketListen';

describe('listenAll', () => {
    it('subscribes the table in order and unsubscribes the same listeners', () => {
        const onMove = () => undefined;
        const onOver = () => undefined;
        const stop = listenAll({'move_made': onMove, 'game_over': onOver});
        expect(calls).toEqual(['on move_made', 'on game_over']);
        expect(gameSocket.on).toHaveBeenCalledWith('move_made', onMove);

        stop();
        expect(calls).toEqual(['on move_made', 'on game_over', 'off move_made', 'off game_over']);
        expect(gameSocket.off).toHaveBeenCalledWith('move_made', onMove);
        expect(gameSocket.off).toHaveBeenCalledWith('game_over', onOver);
    });
});
