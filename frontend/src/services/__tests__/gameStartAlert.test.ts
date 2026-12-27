// "Your game has started" in a hidden tab (task 44.15): a hidden tab gets the louder sound, the notification and a
// blinking title that stops when the tab is shown; a visible tab and a player who turned it off get nothing.

import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {alertGameStart, gameStartAlertEnabled, setGameStartAlert, TITLE_BLINK_MS, type AlertDeps} from '../gameStartAlert';

const TEXTS = {title: 'Your game has started', body: 'Your opponent is waiting'};

function deps(hidden: boolean): AlertDeps & { setHidden: (value: boolean) => void } {
    let isHidden = hidden;
    Object.defineProperty(document, 'hidden', {configurable: true, get: () => isHidden});
    return {
        doc: document, play: vi.fn(), notify: vi.fn(),
        setHidden: (value) => {
            isHidden = value;
            document.dispatchEvent(new Event('visibilitychange'));
        },
    };
}

describe('alertGameStart', () => {
    beforeEach(() => {
        vi.useFakeTimers();
        localStorage.clear();
        document.title = 'Play · regence chess';
    });
    afterEach(() => {
        vi.useRealTimers();
        Reflect.deleteProperty(document, 'hidden');
    });

    it('a hidden tab: the sound, the notification and a title that blinks until the tab is shown', () => {
        const d = deps(true);
        expect(alertGameStart(TEXTS, d)).toBe(true);
        expect(d.play).toHaveBeenCalledTimes(1);
        expect(d.notify).toHaveBeenCalledWith(TEXTS);
        expect(document.title).toBe(TEXTS.title);
        vi.advanceTimersByTime(TITLE_BLINK_MS);
        expect(document.title).toBe('Play · regence chess');
        vi.advanceTimersByTime(TITLE_BLINK_MS);
        expect(document.title).toBe(TEXTS.title);

        d.setHidden(false);
        expect(document.title).toBe('Play · regence chess');
        vi.advanceTimersByTime(TITLE_BLINK_MS * 5);
        expect(document.title).toBe('Play · regence chess');     // the blink has stopped
    });

    it('a visible tab gets nothing from it: the caller plays the ordinary start sound', () => {
        const d = deps(false);
        expect(alertGameStart(TEXTS, d)).toBe(false);
        expect(d.play).not.toHaveBeenCalled();
        expect(d.notify).not.toHaveBeenCalled();
        expect(document.title).toBe('Play · regence chess');
    });

    it('turned off in Settings: nothing, even in a hidden tab; on by default', () => {
        expect(gameStartAlertEnabled()).toBe(true);
        setGameStartAlert(false);
        const d = deps(true);
        expect(alertGameStart(TEXTS, d)).toBe(false);
        expect(d.play).not.toHaveBeenCalled();
        setGameStartAlert(true);
        expect(alertGameStart(TEXTS, d)).toBe(true);
    });

    it('a second start while the first still blinks restores the page title once, not the alert', () => {
        const d = deps(true);
        alertGameStart(TEXTS, d);
        vi.advanceTimersByTime(TITLE_BLINK_MS * 2);              // the title shows the alert again
        alertGameStart(TEXTS, d);
        d.setHidden(false);
        expect(document.title).toBe('Play · regence chess');
    });
});
