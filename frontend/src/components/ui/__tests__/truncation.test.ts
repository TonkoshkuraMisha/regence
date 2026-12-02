// A tooltip only for text that is cut off (ui/truncation.ts): a name that fits gets no tooltip repeating it.

import {describe, expect, it} from 'vitest';
import {titleWhenTruncated} from '../truncation';

function box(scrollWidth: number, clientWidth: number): HTMLElement {
    const el = document.createElement('span');
    Object.defineProperty(el, 'scrollWidth', {value: scrollWidth});
    Object.defineProperty(el, 'clientWidth', {value: clientWidth});
    el.title = 'stale';
    return el;
}

describe('titleWhenTruncated', () => {
    it('names the full text only when it does not fit', () => {
        const cut = box(180, 112);
        titleWhenTruncated(cut, 'a_very_long_player_name');
        expect(cut.title).toBe('a_very_long_player_name');
        const fits = box(80, 112);
        titleWhenTruncated(fits, 'ps1');
        expect(fits.hasAttribute('title')).toBe(false);
    });
});
