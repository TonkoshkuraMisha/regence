// --- FILE: frontend/src/components/chessboard/hooks/__tests__/useOpponentMoveAnimation.test.ts ---
// The opponent's move slides onto its square (task 48.13, step 8): one new opponent move animates - start, then the
// transition on the next frame, then nothing after MOVE_ANIMATION_MS; one's own move, several moves at once and a
// board where the slide may not run do not. Timers and frames are faked.

import {act, renderHook} from '@testing-library/react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {MOVE_ANIMATION_MS, useOpponentMoveAnimation, slideOffset} from '../useOpponentMoveAnimation';

type Move = {from: string; to: string; color: string; castle?: {kingTo: string}};
const E4: Move = {from: 'e2', to: 'e4', color: 'w'};
const E5: Move = {from: 'e7', to: 'e5', color: 'b'};
const NF3: Move = {from: 'g1', to: 'f3', color: 'w'};

type Props = {history: Move[]; animate: boolean};
const setup = (mine: 'w' | 'b', initial: Props) =>
    renderHook((p: Props) => useOpponentMoveAnimation(p.history, mine, p.animate), {initialProps: initial});

beforeEach(() => {
    vi.useFakeTimers({toFake: ['setTimeout', 'clearTimeout', 'requestAnimationFrame', 'cancelAnimationFrame']});
});
afterEach(() => vi.useRealTimers());

describe('useOpponentMoveAnimation', () => {
    it("one opponent move: the start, the slide on the next frame, nothing after it ends", () => {
        const hook = setup('w', {history: [E4], animate: true});
        hook.rerender({history: [E4, E5], animate: true});
        expect(hook.result.current).toEqual({from: 'e7', to: 'e5', go: false});
        act(() => { vi.advanceTimersToNextFrame(); });
        expect(hook.result.current).toEqual({from: 'e7', to: 'e5', go: true});
        act(() => { vi.advanceTimersByTime(MOVE_ANIMATION_MS); });
        expect(hook.result.current).toBeNull();
    });

    it('a Fischer castling move (48.35): the king slides to its own square, not onto the rook it took', () => {
        const hook = setup('w', {history: [E4], animate: true});
        hook.rerender({history: [E4, {from: 'b8', to: 'h8', color: 'b', castle: {kingTo: 'g8'}}], animate: true});
        expect(hook.result.current).toEqual({from: 'b8', to: 'g8', go: false});
    });

    it("one's own move does not slide", () => {
        const hook = setup('w', {history: [E4, E5], animate: true});
        hook.rerender({history: [E4, E5, NF3], animate: true});
        expect(hook.result.current).toBeNull();
    });

    it('several moves at once (a snapshot) and a board where the slide may not run do not slide', () => {
        const hook = setup('w', {history: [], animate: true});
        hook.rerender({history: [E4, E5], animate: true});
        expect(hook.result.current).toBeNull();
        hook.rerender({history: [E4, E5, NF3], animate: true});
        hook.rerender({history: [E4, E5, NF3, {from: 'b8', to: 'c6', color: 'b'}], animate: false});
        expect(hook.result.current).toBeNull();
    });
});

describe('slideOffset (48.13 step 42)', () => {
    it('the piece on the new square starts on the old one, in squares as drawn', () => {
        // Nf6 seen from White: g8 is one file right and two ranks up of f6.
        expect(slideOffset({from: 'g8', to: 'f6', go: false}, 'f6', false)).toEqual({dx: 1, dy: -2, go: false});
        // The same move on a flipped board: the offset is mirrored; the running flag is passed on.
        expect(slideOffset({from: 'g8', to: 'f6', go: true}, 'f6', true)).toEqual({dx: -1, dy: 2, go: true});
    });

    it('nothing for another square or without an animation', () => {
        expect(slideOffset({from: 'g8', to: 'f6', go: false}, 'g8', false)).toBeNull();
        expect(slideOffset(null, 'f6', false)).toBeNull();
    });
});
