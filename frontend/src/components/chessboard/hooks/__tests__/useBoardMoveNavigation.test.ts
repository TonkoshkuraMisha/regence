// --- FILE: frontend/src/components/chessboard/hooks/__tests__/useBoardMoveNavigation.test.ts ---
// Paging through the game on the play board (task 48.13, step 14): the keys and the buttons move alike, each landing on a
// move plays that move's sound, the start plays the plain move sound, a step that changes nothing is silent, and a key
// right after a new move sees the new position (the handlers read the latest props).

import {act, renderHook} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {useBoardMoveNavigation} from '../useBoardMoveNavigation';
import {LIVE_VIEW, START_VIEW} from '../../viewNavigation';

type Props = {history: {san: string}[]; viewIndex: number};

function setup(initial: Props) {
    const setViewIndex = vi.fn();
    const playAudio = vi.fn();
    const onPick = vi.fn();
    const hook = renderHook((p: Props) => useBoardMoveNavigation({...p, setViewIndex, playAudio, onPick}),
        {initialProps: initial});
    return {hook, setViewIndex, playAudio, onPick};
}

const press = (key: string) => act(() => {
    window.dispatchEvent(new KeyboardEvent('keydown', {key, cancelable: true}));
});

const moves = (...sans: string[]) => sans.map((san) => ({san}));

describe('useBoardMoveNavigation', () => {
    it('the buttons and the keys land on the same position with the same sound', () => {
        const {hook, setViewIndex, playAudio} = setup({history: moves('e4', 'e5', 'Qh5', 'Nc6'), viewIndex: LIVE_VIEW});
        act(() => hook.result.current.back());
        press('ArrowLeft');
        expect(setViewIndex.mock.calls).toEqual([[2], [2]]);
        expect(playAudio.mock.calls).toEqual([['move'], ['move']]);
        hook.rerender({history: moves('e4', 'e5', 'Qh5', 'Nc6'), viewIndex: START_VIEW});
        act(() => hook.result.current.last());
        press('End');
        expect(setViewIndex.mock.calls.slice(2)).toEqual([[LIVE_VIEW], [LIVE_VIEW]]);
        expect(playAudio.mock.calls.slice(2)).toEqual([['move'], ['move']]);
    });

    it('a capture landed on sounds as a capture; the start sounds as a plain move', () => {
        const {hook, setViewIndex, playAudio} = setup({history: moves('e4', 'd5', 'exd5'), viewIndex: 1});
        act(() => hook.result.current.forward());
        expect(setViewIndex).toHaveBeenLastCalledWith(LIVE_VIEW);
        expect(playAudio.mock.calls.at(-1)).toEqual(['capture']);
        act(() => hook.result.current.first());
        expect(playAudio.mock.calls.at(-1)).toEqual(['move']);
    });

    it('a step that changes nothing is silent: no moves, or already at that end', () => {
        const {hook, setViewIndex, playAudio} = setup({history: [], viewIndex: LIVE_VIEW});
        act(() => hook.result.current.first());
        press('ArrowLeft');
        hook.rerender({history: moves('e4'), viewIndex: LIVE_VIEW});
        act(() => hook.result.current.forward());
        act(() => hook.result.current.last());
        press('End');
        expect(setViewIndex).not.toHaveBeenCalled();
        expect(playAudio).not.toHaveBeenCalled();
    });

    it('a key right after a new move sees the new move', () => {
        const {hook, setViewIndex} = setup({history: moves('e4'), viewIndex: LIVE_VIEW});
        hook.rerender({history: moves('e4', 'e5', 'Nf3'), viewIndex: LIVE_VIEW});
        press('ArrowLeft');
        expect(setViewIndex).toHaveBeenLastCalledWith(1);
    });

    it('a move picked in the list clears the selection first and shows it once', () => {
        const {hook, setViewIndex, onPick} = setup({history: moves('e4', 'e5', 'Nf3'), viewIndex: LIVE_VIEW});
        act(() => hook.result.current.pick(0));
        expect(onPick).toHaveBeenCalledOnce();
        expect(setViewIndex).toHaveBeenLastCalledWith(0);
        hook.rerender({history: moves('e4', 'e5', 'Nf3'), viewIndex: 0});
        act(() => hook.result.current.pick(2));
        expect(setViewIndex).toHaveBeenLastCalledWith(LIVE_VIEW);
        hook.rerender({history: moves('e4', 'e5', 'Nf3'), viewIndex: LIVE_VIEW});
        act(() => hook.result.current.pick(2));
        expect(setViewIndex).toHaveBeenCalledTimes(2);
        expect(onPick).toHaveBeenCalledTimes(3);
    });
});
