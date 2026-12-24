// The screen scale hook (hooks/useDevicePixelRatio.ts): it starts from window.devicePixelRatio, follows a change that the
// resolution media query reports (zoom, another screen) and then listens for the next one, serves every component with
// one query, lets go when the last component goes, and works without matchMedia or with a ratio of 0.

import {act, renderHook} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {setDevicePixelRatio} from '../../test/devicePixelRatio';
import {useDevicePixelRatio} from '../useDevicePixelRatio';

/** A stand-in for matchMedia that keeps every query made and the listeners on it. */
function fakeMatchMedia() {
    const queries: { media: string; listeners: Set<() => void> }[] = [];
    const matchMedia = vi.fn((media: string) => {
        const query = {media, listeners: new Set<() => void>()};
        queries.push(query);
        return {
            media, matches: true,
            addEventListener: (_type: string, listener: () => void) => query.listeners.add(listener),
            removeEventListener: (_type: string, listener: () => void) => query.listeners.delete(listener),
        };
    });
    return {queries, matchMedia};
}

afterEach(() => {
    setDevicePixelRatio(1);
    vi.unstubAllGlobals();
});

describe('useDevicePixelRatio', () => {
    it('follows a change of the ratio and then listens with a query for the new one', () => {
        const media = fakeMatchMedia();
        vi.stubGlobal('matchMedia', media.matchMedia);
        setDevicePixelRatio(1.25);
        const {result, unmount} = renderHook(() => useDevicePixelRatio());
        expect(result.current).toBe(1.25);
        const first = media.queries.at(-1)!;
        expect(first.media).toBe('(resolution: 1.25dppx)');
        expect(first.listeners.size).toBe(1);

        setDevicePixelRatio(2);
        act(() => [...first.listeners].forEach((listener) => listener()));
        expect(result.current).toBe(2);
        expect(first.listeners.size).toBe(0);
        const next = media.queries.at(-1)!;
        expect(next.media).toBe('(resolution: 2dppx)');
        expect(next.listeners.size).toBe(1);
        unmount();
    });

    it('one query serves every component on the page, and it goes with the last of them', () => {
        const media = fakeMatchMedia();
        vi.stubGlobal('matchMedia', media.matchMedia);
        const first = renderHook(() => useDevicePixelRatio());
        const second = renderHook(() => useDevicePixelRatio());
        expect(media.matchMedia).toHaveBeenCalledTimes(1);
        expect(media.queries[0].listeners.size).toBe(1);
        first.unmount();
        expect(media.queries[0].listeners.size).toBe(1);
        second.unmount();
        expect(media.queries[0].listeners.size).toBe(0);
    });

    it('stops listening once the component is gone', () => {
        const media = fakeMatchMedia();
        vi.stubGlobal('matchMedia', media.matchMedia);
        const {unmount} = renderHook(() => useDevicePixelRatio());
        expect(media.queries.reduce((sum, query) => sum + query.listeners.size, 0)).toBe(1);
        unmount();
        expect(media.queries.reduce((sum, query) => sum + query.listeners.size, 0)).toBe(0);
    });

    it('reads the ratio as it is where there is no matchMedia', () => {
        vi.stubGlobal('matchMedia', undefined);
        setDevicePixelRatio(1.5);
        const {result} = renderHook(() => useDevicePixelRatio());
        expect(result.current).toBe(1.5);
    });

    it('a ratio the browser gives as 0 counts as 1', () => {
        vi.stubGlobal('matchMedia', undefined);
        setDevicePixelRatio(0);
        const {result} = renderHook(() => useDevicePixelRatio());
        expect(result.current).toBe(1);
    });
});
