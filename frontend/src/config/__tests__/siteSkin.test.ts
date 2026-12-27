// Site skins (owner decision 14.12.2026): "classic wood" - the palette before 13.12.2026 - is the default, "calm charcoal"
// is a choice, saved in this browser and put on <html> as data-skin. jsdom computes no stylesheet, so the token values
// are read from index.css itself: the @theme defaults must equal the classic block, and every skin must set the same
// tokens, or a page would mix two skins. The skins' chunk that a release removed reloads the page onto the new release
// (task 39.176).
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {DEFAULT_SITE_SKIN, SITE_SKINS, applySiteSkin, getSavedSiteSkin} from '../siteSkin';

const indexCss = readFileSync(resolve(__dirname, '../../index.css'), 'utf8');
const css = readFileSync(resolve(__dirname, '../../styles/siteSkins.css'), 'utf8');
const tailwindTheme = readFileSync(resolve(__dirname, '../../../node_modules/tailwindcss/theme.css'), 'utf8');
const skinAssets = readFileSync(resolve(__dirname, '../../styles/siteSkinAssets.ts'), 'utf8');

/** The font families the skins' chunk brings: the family each @fontsource-variable package it imports declares. */
function familiesOfTheChunk(): Set<string> {
    const packages = [...skinAssets.matchAll(/^import '(@fontsource-variable\/[a-z-]+)';$/gm)].map((m) => m[1]);
    expect(packages.length).toBeGreaterThan(0);
    return new Set(packages.flatMap((name) => {
        const faces = readFileSync(resolve(__dirname, '../../../node_modules', name, 'index.css'), 'utf8');
        return [...faces.matchAll(/font-family: '([^']+)'/g)].map((m) => m[1]);
    }));
}

/** The colour tokens a block declares: name -> value. */
function tokens(block: string): Map<string, string> {
    return new Map([...block.matchAll(/(--color-[a-z0-9-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
}

/** Every custom property a block declares (colours and the style tokens): name -> value. */
function declarations(block: string): Map<string, string> {
    return new Map([...block.matchAll(/(--[a-z0-9-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
}

/** A block of the skins' stylesheet, or (source = indexCss) of index.css. */
function block(selector: string, source = css): string {
    const start = source.indexOf(`${selector} {`);
    expect(start, selector).toBeGreaterThanOrEqual(0);
    return source.slice(start, source.indexOf('}', start));
}

/** The tokens a skin repaints (text, surfaces, room, accent); the board squares and the paper stay the same. */
const SKIN_TOKEN = /^--color-(boxwood|acacia|room|amber)/;
// What a style skin may set besides the colours (22.12.2026): the headings' face and the corners' radius.
const STYLE_TOKEN = /^--(font-serif|radius(-(xs|sm|md|lg|xl|2xl))?)$/;

/** Linear sRGB of a colour written as #RRGGBB or oklch(L% C H) (the two forms index.css and Tailwind use). */
function linearRgb(value: string): number[] {
    const hex = /^#([0-9a-f]{6})$/i.exec(value);
    if (hex) {
        return [0, 2, 4].map((i) => {
            const c = parseInt(hex[1].slice(i, i + 2), 16) / 255;
            return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
        });
    }
    const ok = /^oklch\(([\d.]+)%\s+([\d.]+)\s+([\d.]+)\)$/.exec(value);
    if (!ok) throw new Error(`unknown colour ${value}`);
    const lightness = Number(ok[1]) / 100;
    const hue = (Number(ok[3]) * Math.PI) / 180;
    const a = Number(ok[2]) * Math.cos(hue);
    const b = Number(ok[2]) * Math.sin(hue);
    const l = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3;
    const m = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3;
    const s = (lightness - 0.0894841775 * a - 1.291485548 * b) ** 3;
    return [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
        -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
        -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s].map((c) => Math.min(1, Math.max(0, c)));
}

/** WCAG 2 contrast ratio of two colours. */
function contrast(first: string, second: string): number {
    const luminance = (value: string) => {
        const [r, g, b] = linearRgb(value);
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const [light, dark] = [luminance(first), luminance(second)].sort((x, y) => y - x);
    return (light + 0.05) / (dark + 0.05);
}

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
    const theme = tokens(block('@theme', indexCss));

    it('index.css keeps each skin\'s room colour - the page background before the skins\' stylesheet arrives', () => {
        for (const skin of SITE_SKINS) {
            expect(tokens(block(`[data-skin="${skin}"]`, indexCss)).get('--color-room'), skin)
                .toBe(tokens(block(`[data-skin="${skin}"]`)).get('--color-room'));
        }
    });

    it('every skin has its block, and all of them repaint the same colour tokens', () => {
        const names = SITE_SKINS.map((skin) => [...tokens(block(`[data-skin="${skin}"]`)).keys()]
            .filter((name) => SKIN_TOKEN.test(name)).sort());
        expect(names[0].length).toBeGreaterThan(0);
        for (const list of names) expect(list).toEqual(names[0]);
        for (const skin of SITE_SKINS) {
            const extra = [...declarations(block(`[data-skin="${skin}"]`)).keys()].filter((name) => !SKIN_TOKEN.test(name));
            expect(extra.filter((name) => !STYLE_TOKEN.test(name)), skin).toEqual([]);
        }
    });

    it('a skin with its own heading face names a font the skins\' chunk brings, and the chunk brings no other', () => {
        const brought = familiesOfTheChunk();
        const named = new Set<string>();
        let withFace = 0;
        for (const skin of SITE_SKINS) {
            const face = declarations(block(`[data-skin="${skin}"]`)).get('--font-serif');
            if (!face) continue;
            withFace += 1;
            const family = /^'([A-Za-z ]+ Variable)'/.exec(face)?.[1];
            expect(family, skin).toBeDefined();
            expect(brought.has(family!), `${skin}: ${family}`).toBe(true);
            named.add(family!);
        }
        expect(withFace).toBeGreaterThanOrEqual(7);
        expect([...brought].sort()).toEqual([...named].sort());
        // The skins players had before 22.12 keep their headings: no face of their own.
        for (const skin of ['classic', 'calm'] as const) {
            expect(declarations(block(`[data-skin="${skin}"]`)).has('--font-serif'), skin).toBe(false);
        }
    });

    it('the skins\' chunk loads with their stylesheet and every heading face', async () => {
        expect(skinAssets).toMatch(/^import '\.\/siteSkins\.css';$/m);
        await expect(import('../../styles/siteSkinAssets')).resolves.toBeDefined();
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

    // Task 48.21: every skin is readable. The floor is what the default skin already reaches - WCAG AA (4.5:1) for every
    // text token on every surface it is drawn on, white text on the filled buttons (amber 700-950) and the light text
    // of a selected tab (amber-100 on amber-800); the high-contrast skin reaches AAA (7:1) for its text.
    const TEXT = ['boxwood-light', 'boxwood', 'boxwood-dark', 'amber-200', 'amber-300', 'amber-400'];
    const SURFACES = ['room-dark', 'room', 'acacia-dark', 'acacia'];
    const AA = 4.5;
    const AAA = 7;

    it.each(SITE_SKINS.map((skin) => [skin]))('%s: text reads on every surface (WCAG contrast)', (skin) => {
        const palette = tokens(block(`[data-skin="${skin}"]`));
        const color = (name: string) => palette.get(`--color-${name}`) ?? '#FFFFFF';
        const floor = skin === 'contrast' ? AAA : AA;
        for (const text of TEXT) {
            for (const surface of SURFACES) {
                expect(contrast(color(text), color(surface)), `${text} on ${surface}`).toBeGreaterThanOrEqual(floor);
            }
        }
        for (const button of ['amber-700', 'amber-800', 'amber-900', 'amber-950']) {
            expect(contrast('#FFFFFF', color(button)), `white on ${button}`).toBeGreaterThanOrEqual(AA);
        }
        expect(contrast(color('amber-100'), color('amber-800')), 'amber-100 on amber-800').toBeGreaterThanOrEqual(AA);
    });

    it('calm charcoal keeps the palette of 13.12.2026', () => {
        const calm = tokens(block('[data-skin="calm"]'));
        expect(calm.get('--color-boxwood')).toBe('#D2C4AC');
        expect(calm.get('--color-acacia')).toBe('#241D17');
        expect(calm.get('--color-room')).toBe('#1A1612');
        expect(calm.get('--color-amber-500')).toBe('#C0923F');
    });
});

describe('the skins chunk (task 39.176)', () => {
    afterEach(() => {
        vi.doUnmock('../../services/staleBundle');
        vi.doUnmock('../../styles/siteSkinAssets');
        vi.resetModules();
    });

    it('a chunk a release removed reloads the page onto the new release, and the next load asks again', async () => {
        vi.resetModules();
        const reload = vi.fn(() => true);
        vi.doMock('../../services/staleBundle', () => ({reloadIfStaleChunk: reload}));
        vi.doMock('../../styles/siteSkinAssets', () => {
            throw new Error('Failed to fetch dynamically imported module: https://regence.club/assets/siteSkinAssets-x.js');
        });
        const {loadSkinStyles} = await import('../siteSkin');
        await loadSkinStyles();
        expect(reload).toHaveBeenCalledTimes(1);
        await loadSkinStyles();   // a failed load is not kept: the chunk is asked for again
        expect(reload).toHaveBeenCalledTimes(2);
    });
});
