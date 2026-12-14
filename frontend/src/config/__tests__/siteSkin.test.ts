// Site skins (owner decision 14.12.2026): "classic wood" - the palette before 13.12.2026 - is the default, "calm charcoal"
// is a choice, saved in this browser and put on <html> as data-skin. jsdom computes no stylesheet, so the token values
// are read from index.css itself: the @theme defaults must equal the classic block, and every skin must set the same
// tokens, or a page would mix two skins.
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {afterEach, beforeEach, describe, expect, it} from 'vitest';
import {DEFAULT_SITE_SKIN, SITE_SKINS, applySiteSkin, getSavedSiteSkin} from '../siteSkin';

const css = readFileSync(resolve(__dirname, '../../index.css'), 'utf8');
const tailwindTheme = readFileSync(resolve(__dirname, '../../../node_modules/tailwindcss/theme.css'), 'utf8');

/** The colour tokens a block declares: name -> value. */
function tokens(block: string): Map<string, string> {
    return new Map([...block.matchAll(/(--color-[a-z0-9-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
}

function block(selector: string): string {
    const start = css.indexOf(`${selector} {`);
    expect(start, selector).toBeGreaterThanOrEqual(0);
    return css.slice(start, css.indexOf('}', start));
}

/** The tokens a skin repaints (text, surfaces, room, accent); the board squares and the paper stay the same. */
const SKIN_TOKEN = /^--color-(boxwood|acacia|room|amber)/;

beforeEach(() => localStorage.clear());
afterEach(() => {
    delete document.documentElement.dataset.skin;
});

describe('site skin choice', () => {
    it('classic wood is the default, also for an unknown saved value', () => {
        expect(DEFAULT_SITE_SKIN).toBe('classic');
        expect(getSavedSiteSkin()).toBe('classic');
        localStorage.setItem('regence_site_skin', 'neon');
        expect(getSavedSiteSkin()).toBe('classic');
    });

    it('a chosen skin is put on the page and remembered', () => {
        applySiteSkin('calm', true);
        expect(document.documentElement.dataset.skin).toBe('calm');
        expect(getSavedSiteSkin()).toBe('calm');
        applySiteSkin();   // a later start reads the saved choice
        expect(document.documentElement.dataset.skin).toBe('calm');
    });

    it('applying without persist changes the page only', () => {
        applySiteSkin('calm');
        expect(document.documentElement.dataset.skin).toBe('calm');
        expect(getSavedSiteSkin()).toBe('classic');
    });
});

describe('site skin palettes in index.css', () => {
    const theme = tokens(block('@theme'));

    it('every skin has its block, and all of them repaint the same tokens', () => {
        const names = SITE_SKINS.map((skin) => [...tokens(block(`[data-skin="${skin}"]`)).keys()].sort());
        expect(names[0].length).toBeGreaterThan(0);
        for (const list of names) expect(list).toEqual(names[0]);
        expect(names[0].every((name) => SKIN_TOKEN.test(name))).toBe(true);
    });

    it('the defaults of @theme are the classic skin: the palette before 13.12.2026', () => {
        const classic = tokens(block('[data-skin="classic"]'));
        const defaults = tokens(tailwindTheme);
        for (const [name, value] of classic) {
            expect(theme.get(name) ?? defaults.get(name), name).toBe(value);
        }
        expect(classic.get('--color-boxwood')).toBe('#E6C998');
        expect(classic.get('--color-acacia')).toBe('#5C3A21');
        expect(classic.get('--color-room')).toBe('#2C221C');
        // The accent is Tailwind's own amber: @theme does not override it.
        expect([...theme.keys()].some((name) => name.startsWith('--color-amber'))).toBe(false);
    });

    it('calm charcoal keeps the palette of 13.12.2026', () => {
        const calm = tokens(block('[data-skin="calm"]'));
        expect(calm.get('--color-boxwood')).toBe('#D2C4AC');
        expect(calm.get('--color-acacia')).toBe('#241D17');
        expect(calm.get('--color-room')).toBe('#1A1612');
        expect(calm.get('--color-amber-500')).toBe('#C0923F');
    });
});
