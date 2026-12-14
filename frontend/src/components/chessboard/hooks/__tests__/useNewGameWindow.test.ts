// --- FILE: frontend/src/components/chessboard/hooks/__tests__/useNewGameWindow.test.ts ---
// The "New game" window (task 48.13, step 10): opens and closes on request, is hidden in the very render a game starts in
// and does not come back by itself when the game ends.

import {act, renderHook} from '@testing-library/react';
import {describe, expect, it} from 'vitest';
import {useNewGameWindow} from '../useNewGameWindow';

describe('useNewGameWindow', () => {
    it('opens and closes on request', () => {
        const hook = renderHook(({running}) => useNewGameWindow(running), {initialProps: {running: false}});
        expect(hook.result.current.shown).toBe(false);
        act(() => hook.result.current.open());
        expect(hook.result.current.shown).toBe(true);
        act(() => hook.result.current.close());
        expect(hook.result.current.shown).toBe(false);
    });

    it('a game starting hides it at once, and it stays closed after the game', () => {
        const seen: boolean[] = [];
        const hook = renderHook(({running}) => {
            const window = useNewGameWindow(running);
            seen.push(window.shown);
            return window;
        }, {initialProps: {running: false}});
        act(() => hook.result.current.open());
        seen.length = 0;
        hook.rerender({running: true});
        expect(seen.every((shown) => !shown)).toBe(true);
        hook.rerender({running: false});
        expect(hook.result.current.shown).toBe(false);
    });

    it('cannot be opened while a game runs', () => {
        const hook = renderHook(({running}) => useNewGameWindow(running), {initialProps: {running: true}});
        act(() => hook.result.current.open());
        expect(hook.result.current.shown).toBe(false);
    });
});
