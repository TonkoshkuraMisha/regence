// --- FILE: frontend/src/components/chessboard/hooks/__tests__/useLater.test.ts ---
// useLater (task 42.20): a delayed action runs on time while the component lives, and never after it unmounted - the
// "draw declined" and "link copied" statuses used to clear themselves into a board that was already gone.

import {renderHook} from '@testing-library/react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {useLater} from '../useLater';

describe('useLater', () => {
    beforeEach(() => {
        vi.useFakeTimers();
    });

    afterEach(() => {
        vi.useRealTimers();
    });

    it('runs the action after the delay, once', () => {
        const action = vi.fn();
        const {result} = renderHook(() => useLater());
        result.current(action, 3000);
        vi.advanceTimersByTime(2999);
        expect(action).not.toHaveBeenCalled();
        vi.advanceTimersByTime(1);
        expect(action).toHaveBeenCalledTimes(1);
        vi.advanceTimersByTime(10_000);
        expect(action).toHaveBeenCalledTimes(1);
    });

    it('drops every pending action when the component unmounts', () => {
        const first = vi.fn();
        const second = vi.fn();
        const {result, unmount} = renderHook(() => useLater());
        result.current(first, 2500);
        result.current(second, 3000);
        unmount();
        vi.advanceTimersByTime(10_000);
        expect(first).not.toHaveBeenCalled();
        expect(second).not.toHaveBeenCalled();
        expect(vi.getTimerCount()).toBe(0);
    });

    it('keeps the same function across renders, so effects that use it do not restart', () => {
        const {result, rerender} = renderHook(() => useLater());
        const before = result.current;
        rerender();
        expect(result.current).toBe(before);
    });
});
