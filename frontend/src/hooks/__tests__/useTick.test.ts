// --- FILE: frontend/src/hooks/__tests__/useTick.test.ts ---
// Work that pauses in a hidden tab (task 48.18): it repeats while the page is visible, stops while the tab is hidden, and
// on the way back runs at once before resuming; stopping ends it for good. Fake timers and a scripted document.hidden.

import {renderHook} from '@testing-library/react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {everyWhileVisible, useTick} from '../useTick';

let hidden = false;

function setHidden(value: boolean) {
    hidden = value;
    document.dispatchEvent(new Event('visibilitychange'));
}

beforeEach(() => {
    vi.useFakeTimers();
    hidden = false;
    Object.defineProperty(document, 'hidden', {configurable: true, get: () => hidden});
});

afterEach(() => {
    vi.useRealTimers();
    delete (document as {hidden?: boolean}).hidden;
});

describe('everyWhileVisible', () => {
    it('repeats while visible, pauses while hidden, catches up at once on return', () => {
        const work = vi.fn();
        const stop = everyWhileVisible(work, 1000);
        vi.advanceTimersByTime(3000);
        expect(work).toHaveBeenCalledTimes(3);

        setHidden(true);
        vi.advanceTimersByTime(60_000);            // a minute in the background: nothing runs
        expect(work).toHaveBeenCalledTimes(3);

        setHidden(false);                           // back: fresh at once...
        expect(work).toHaveBeenCalledTimes(4);
        vi.advanceTimersByTime(1000);               // ...and on schedule again
        expect(work).toHaveBeenCalledTimes(5);

        stop();
        vi.advanceTimersByTime(10_000);
        setHidden(true);
        setHidden(false);                           // stopped for good: a visibility change does not revive it
        expect(work).toHaveBeenCalledTimes(5);
    });

    it('started in a hidden tab, it waits for the tab to be shown', () => {
        hidden = true;
        const work = vi.fn();
        const stop = everyWhileVisible(work, 500);
        vi.advanceTimersByTime(5000);
        expect(work).not.toHaveBeenCalled();
        setHidden(false);
        expect(work).toHaveBeenCalledTimes(1);
        stop();
    });
});

describe('useTick', () => {
    it('runs the latest work, stops when inactive or unmounted', () => {
        const first = vi.fn();
        const second = vi.fn();
        const {rerender, unmount} = renderHook(({work, active}) => useTick(work, 1000, active),
            {initialProps: {work: first, active: true}});
        vi.advanceTimersByTime(1000);
        expect(first).toHaveBeenCalledTimes(1);
        rerender({work: second, active: true});
        vi.advanceTimersByTime(1000);
        expect(second).toHaveBeenCalledTimes(1);
        rerender({work: second, active: false});
        vi.advanceTimersByTime(5000);
        expect(second).toHaveBeenCalledTimes(1);
        rerender({work: second, active: true});
        unmount();
        vi.advanceTimersByTime(5000);
        expect(second).toHaveBeenCalledTimes(1);
    });
});
