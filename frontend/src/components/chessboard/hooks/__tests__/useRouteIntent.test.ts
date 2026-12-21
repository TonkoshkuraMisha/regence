// Taking a route intent once (task 48.13, step 23): the intent is acted on when it arrives and then cleared; an intent the
// board cannot take now stays in place and is not cleared; a later render with the same intent does nothing; a new
// intent is taken again.

import {renderHook} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {NOT_NOW, useRouteIntent} from '../useRouteIntent';

type Props = {intent: string | null; busy: boolean};

function setup(initial: Props) {
    const clear = vi.fn();
    const taken: string[] = [];
    const view = renderHook(({intent, busy}: Props) => useRouteIntent(intent, (value) => {
        if (busy) return NOT_NOW;
        taken.push(value);
    }, clear), {initialProps: initial});
    return {...view, clear, taken};
}

describe('useRouteIntent', () => {
    it('acts on an intent when it arrives and clears it once', () => {
        const {rerender, clear, taken} = setup({intent: null, busy: false});
        expect(clear).not.toHaveBeenCalled();
        rerender({intent: 'fen-1', busy: false});
        expect(taken).toEqual(['fen-1']);
        expect(clear).toHaveBeenCalledTimes(1);
        rerender({intent: 'fen-1', busy: false});              // the same intent on a later render
        expect(taken).toEqual(['fen-1']);
        expect(clear).toHaveBeenCalledTimes(1);
        rerender({intent: 'fen-2', busy: false});              // a new one is taken again
        expect(taken).toEqual(['fen-1', 'fen-2']);
        expect(clear).toHaveBeenCalledTimes(2);
    });

    it('an intent the board cannot take now is neither acted on nor cleared', () => {
        const {clear, taken} = setup({intent: 'spectate-7', busy: true});
        expect(taken).toEqual([]);
        expect(clear).not.toHaveBeenCalled();
    });
});
