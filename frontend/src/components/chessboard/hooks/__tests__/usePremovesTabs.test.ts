// Two tabs of one live game share one premove queue (task 41.8): a change in either shows in both, only the tab that
// changed it last executes it, and closing that tab clears it in the others. A BroadcastChannel stand-in delivers
// messages at once between the hooks of one test.

import {act, renderHook} from '@testing-library/react';
import {Chess} from 'chess.js';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {usePremoves, type UsePremovesOptions} from '../usePremoves';

class FakeChannel {
    static open: FakeChannel[] = [];
    onmessage: ((event: MessageEvent) => void) | null = null;
    constructor(readonly name: string) {
        FakeChannel.open.push(this);
    }
    postMessage(data: unknown) {
        for (const other of FakeChannel.open) {
            if (other !== this && other.name === this.name) other.onmessage?.({data} as MessageEvent);
        }
    }
    close() {
        FakeChannel.open = FakeChannel.open.filter((c) => c !== this);
    }
}

// Black to move (the opponent of a white player), then White to move after 1...e5.
const OPPONENT_TO_MOVE = new Chess('rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1');
const MY_TURN = new Chess('rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2');

function tab(executeMove: UsePremovesOptions['executeMove']) {
    return renderHook((props: { game: Chess }) => usePremoves({
        game: props.game, myColor: 'white', gameOverResult: null, viewIndex: -1, isOpponentControlled: true,
        executeMove, playAudio: () => undefined, clearSelection: () => undefined, openPromotionDialog: () => undefined,
        syncKey: '77',
    }), {initialProps: {game: OPPONENT_TO_MOVE}});
}

describe('premoves across tabs (41.8)', () => {
    beforeEach(() => {
        FakeChannel.open = [];
        vi.stubGlobal('BroadcastChannel', FakeChannel);
    });
    afterEach(() => vi.unstubAllGlobals());

    it('a premove set in one tab shows in the other and is executed by one tab only', () => {
        const moveA = vi.fn(() => true);
        const moveB = vi.fn(() => true);
        const a = tab(moveA);
        const b = tab(moveB);
        act(() => a.result.current.scheduleOrPromotePremove('g1', 'f3'));
        expect(b.result.current.premoves).toEqual([{from: 'g1', to: 'f3', promotion: undefined}]);

        a.rerender({game: MY_TURN});
        b.rerender({game: MY_TURN});
        expect(moveA).toHaveBeenCalledTimes(1);
        expect(moveB).not.toHaveBeenCalled();
        expect(b.result.current.premoves).toEqual([]);   // the owner's execution emptied the queue everywhere
    });

    it('the tab that changed the queue last takes it over; a clear anywhere clears it everywhere', () => {
        const moveA = vi.fn(() => true);
        const moveB = vi.fn(() => true);
        const a = tab(moveA);
        const b = tab(moveB);
        act(() => a.result.current.scheduleOrPromotePremove('g1', 'f3'));
        act(() => b.result.current.scheduleOrPromotePremove('f3', 'g5'));   // extends the shared queue in tab B
        expect(a.result.current.premoves).toHaveLength(2);
        a.rerender({game: MY_TURN});
        b.rerender({game: MY_TURN});
        // Only tab B executes, from the head of the queue (the test board does not advance, so B goes on down the queue).
        expect(moveB.mock.calls[0]).toEqual(['g1', 'f3', 'q', true]);
        expect(moveA).not.toHaveBeenCalled();

        act(() => a.result.current.setPremove(null));
        expect(b.result.current.premoves).toEqual([]);
    });

    it('closing the tab that owns the queue clears it in the other tabs', () => {
        const a = tab(vi.fn(() => true));
        const b = tab(vi.fn(() => true));
        act(() => a.result.current.scheduleOrPromotePremove('g1', 'f3'));
        a.unmount();
        expect(b.result.current.premoves).toEqual([]);
    });
});
