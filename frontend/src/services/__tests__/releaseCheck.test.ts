// A tab kept open across a release (production 06.12.2026: the owner's phone ran the old code after a deploy): the page
// compares its own entry script with the one a fresh index.html names and reloads outside a game - never mid-game (no
// banner either: owner's decision, a phone has pull-to-refresh).

import {renderHook} from '@testing-library/react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {
    checkForNewRelease, currentEntry, entryOf, isNewer, resetReleaseCheckForTests, setGameInProgress, useReleaseHold,
} from '../releaseCheck';
import {getBreadcrumbs} from '../breadcrumbs';

const OLD = '/assets/index-BglcL_q0.js';
const NEW = '/assets/index-Cs9VotWi.js';
const html = (entry: string) => `<!doctype html><html><head><script type="module" crossorigin src="${entry}"></script></head></html>`;

beforeEach(() => {
    const script = document.createElement('script');
    script.type = 'module';
    script.setAttribute('src', OLD);
    script.dataset.test = 'entry';
    document.head.appendChild(script);
});
afterEach(() => {
    document.querySelectorAll('script[data-test="entry"]').forEach((node) => node.remove());
    resetReleaseCheckForTests();
});

describe('releaseCheck', () => {
    it('reads its own entry and the served one, and tells a newer release', () => {
        expect(currentEntry()).toBe(OLD);
        expect(entryOf(html(NEW))).toBe(NEW);
        expect(isNewer(OLD, NEW)).toBe(true);
        expect(isNewer(OLD, OLD)).toBe(false);
        expect(isNewer(OLD, null)).toBe(false);   // an unreadable answer is not a new release
        expect(isNewer(null, NEW)).toBe(false);   // development: no hashed entry, no check
    });

    it('outside a game a newer release reloads the page', async () => {
        const reload = vi.fn();
        await checkForNewRelease(async () => html(NEW), reload);
        expect(reload).toHaveBeenCalledTimes(1);
        // The new page's "reload" report says why (task 39.60).
        expect(getBreadcrumbs().at(-1)).toMatchObject({kind: 'reload', name: `new release ${NEW}`});
    });

    it('the same release, or no network, changes nothing', async () => {
        const reload = vi.fn();
        await checkForNewRelease(async () => html(OLD), reload);
        await checkForNewRelease(async () => {
            throw new Error('offline');
        }, reload);
        expect(reload).not.toHaveBeenCalled();
    });

    it('during a live game it never reloads; the first check after the game does', async () => {
        const reload = vi.fn();
        setGameInProgress(true);
        await checkForNewRelease(async () => html(NEW), reload);
        expect(reload).not.toHaveBeenCalled();
        // The game ends: still no reload at that moment (the player reads the result) - the next check takes it.
        setGameInProgress(false);
        expect(reload).not.toHaveBeenCalled();
        await checkForNewRelease(async () => html(NEW), reload);
        expect(reload).toHaveBeenCalledTimes(1);
    });

    it('unsaved work outside a game holds the release back too - a draft, a timed run, an exam (task 45.9)', async () => {
        const reload = vi.fn();
        const draft = renderHook(({on}) => useReleaseHold(on), {initialProps: {on: true}});
        const timedRun = renderHook(() => useReleaseHold(true));
        await checkForNewRelease(async () => html(NEW), reload);
        expect(reload).not.toHaveBeenCalled();
        draft.rerender({on: false});                      // the message was sent: its hold is gone
        await checkForNewRelease(async () => html(NEW), reload);
        expect(reload).not.toHaveBeenCalled();            // the timed run still holds it
        timedRun.unmount();                               // the run's page is left
        await checkForNewRelease(async () => html(NEW), reload);
        expect(reload).toHaveBeenCalledTimes(1);
    });
});
