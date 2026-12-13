// The first visit follows the browser's language (task 41.23, owner decision 06.12.2026): Ukrainian for a browser set
// to Ukrainian, English for every other language, and the player's stored choice always wins. Each case loads the i18n
// module afresh, as a page load does, with the browser's language list and the stored choice set before it.

import {afterEach, describe, expect, it, vi} from 'vitest';

const STORAGE_KEY = 'regence_language';
const realLanguages = Object.getOwnPropertyDescriptor(window.navigator, 'languages');

function setBrowserLanguages(languages: string[]) {
    Object.defineProperty(window.navigator, 'languages', {value: languages, configurable: true});
}

async function loadPage() {
    vi.resetModules();
    return import('../index');
}

afterEach(() => {
    localStorage.clear();
    if (realLanguages) Object.defineProperty(window.navigator, 'languages', realLanguages);
    else delete (window.navigator as {languages?: unknown}).languages;
});

describe('first-visit language', () => {
    it.each([
        [['uk-UA', 'en-US'], 'uk'],
        [['uk'], 'uk'],
        [['de-DE', 'uk', 'en'], 'uk'], // the first language the site has
        [['en-GB', 'uk'], 'en'],
        [['de-DE', 'fr'], 'en'],       // no supported language - English, the default
        [[], 'en'],
    ])('browser %j opens the site in %s, sets <html lang> and stores nothing', async (languages, expected) => {
        setBrowserLanguages(languages);
        const i18n = await loadPage();
        expect(i18n.getLanguage()).toBe(expected);
        expect(document.documentElement.lang).toBe(expected);
        expect(localStorage.getItem(STORAGE_KEY)).toBeNull();
    });

    it("the player's stored choice wins over the browser", async () => {
        setBrowserLanguages(['uk-UA']);
        localStorage.setItem(STORAGE_KEY, 'en');
        expect((await loadPage()).getLanguage()).toBe('en');
    });

    it('a choice made on the site is remembered for the next visit', async () => {
        setBrowserLanguages(['uk-UA']);
        const first = await loadPage();
        first.setLanguage('en');
        expect((await loadPage()).getLanguage()).toBe('en');
    });
});

describe('a language asked for by the link (?lang=, task 48.11)', () => {
    afterEach(() => {
        window.history.replaceState(null, '', '/');
    });

    it('opens the page in that language over the browser, without storing it', async () => {
        setBrowserLanguages(['en-US']);
        window.history.replaceState(null, '', '/?lang=uk');
        const i18n = await loadPage();
        expect(i18n.getLanguage()).toBe('uk');
        expect(document.documentElement.lang).toBe('uk');
        expect(localStorage.getItem(STORAGE_KEY)).toBeNull();
    });

    it("never overrides the player's own stored choice", async () => {
        localStorage.setItem(STORAGE_KEY, 'en');
        window.history.replaceState(null, '', '/?lang=uk');
        expect((await loadPage()).getLanguage()).toBe('en');
    });

    it('an unknown language in the link is ignored', async () => {
        setBrowserLanguages(['uk-UA']);
        window.history.replaceState(null, '', '/?lang=xx');
        expect((await loadPage()).getLanguage()).toBe('uk');
    });
});
