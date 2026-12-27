// Lazy language catalogs (task 36.13): English is always there; another catalog that is not loaded yet gives English,
// not a "missing" report; choosing that language fetches the catalog first and switches only then, and a later choice
// wins over a catalog that arrives late. A catalog a release removed reloads the page into the language just stored;
// any other failure keeps the page's language (task 39.176).

import {afterEach, describe, expect, it, vi} from 'vitest';
import {CATALOGS, LANGUAGE_STORAGE_KEY, catalogLoaded, getLanguage, loadCatalog, setLanguage, translate} from '..';

const UK = CATALOGS.uk!;

afterEach(async () => {
    CATALOGS.uk = UK;
    setLanguage('en', {persist: false});
});

describe('lazy catalogs', () => {
    it('a catalog that is not loaded falls back to English', () => {
        delete CATALOGS.uk;
        expect(catalogLoaded('uk')).toBe(false);
        expect(translate('uk', 'common.close')).toBe('Close');
    });

    it('choosing a language fetches its catalog first, then switches', async () => {
        delete CATALOGS.uk;
        setLanguage('uk', {persist: false});
        expect(getLanguage()).toBe('en');  // still English while the chunk is on its way
        await loadCatalog('uk');
        await Promise.resolve();
        expect(getLanguage()).toBe('uk');
        expect(translate('uk', 'common.close')).toBe('Закрити');
    });

    it('a later choice wins over a catalog that arrives late', async () => {
        delete CATALOGS.uk;
        setLanguage('uk', {persist: false});
        setLanguage('en', {persist: false});
        await loadCatalog('uk');
        await Promise.resolve();
        expect(getLanguage()).toBe('en');
    });
});

describe('a catalog that does not load (task 39.176)', () => {
    afterEach(() => {
        vi.doUnmock('../../services/staleBundle');
        vi.resetModules();
        vi.restoreAllMocks();
        localStorage.clear();
    });

    /** A fresh i18n module whose stale-chunk check answers `reloads` (the test setup has loaded the real one already). */
    async function freshI18n(reloads: boolean) {
        vi.resetModules();
        const reload = vi.fn(() => reloads);
        vi.doMock('../../services/staleBundle', () => ({reloadIfStaleChunk: reload}));
        return {i18n: await import('..'), reload};
    }

    it('a catalog a release removed reloads the page, which starts in the language just stored', async () => {
        const {i18n, reload} = await freshI18n(true);
        const chunkGone = new Error('Failed to fetch dynamically imported module: https://regence.club/assets/uk-x.js');
        const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
        i18n.CATALOG_LOADERS.uk = () => Promise.reject(chunkGone);
        i18n.setLanguage('uk');
        await vi.waitFor(() => expect(reload).toHaveBeenCalledWith(chunkGone));
        expect(localStorage.getItem(LANGUAGE_STORAGE_KEY)).toBe('uk');
        expect(i18n.getLanguage()).toBe('en');
        expect(warn).not.toHaveBeenCalled();
    });

    it('any other failure keeps the page in its language and only warns', async () => {
        const {i18n, reload} = await freshI18n(false);
        const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
        i18n.CATALOG_LOADERS.uk = () => Promise.reject(new Error('storage quota'));
        i18n.setLanguage('uk', {persist: false});
        await vi.waitFor(() => expect(warn).toHaveBeenCalled());
        expect(reload).toHaveBeenCalledTimes(1);
        expect(i18n.getLanguage()).toBe('en');
    });

    it('a start catalog a release removed reloads the page instead of painting it', async () => {
        localStorage.setItem(LANGUAGE_STORAGE_KEY, 'uk');
        const {i18n, reload} = await freshI18n(true);
        expect(i18n.getLanguage()).toBe('uk');
        const chunkGone = new Error('Failed to fetch dynamically imported module: https://regence.club/assets/uk-x.js');
        const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
        i18n.CATALOG_LOADERS.uk = () => Promise.reject(chunkGone);
        expect(await i18n.loadStartCatalog()).toBe(false);
        expect(reload).toHaveBeenCalledWith(chunkGone);
        expect(warn).not.toHaveBeenCalled();
    });

    it('any other start failure, or that reload spent, paints the page in English and keeps the stored choice', async () => {
        localStorage.setItem(LANGUAGE_STORAGE_KEY, 'uk');
        const {i18n} = await freshI18n(false);
        const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
        i18n.CATALOG_LOADERS.uk = () => Promise.reject(new Error('Failed to fetch dynamically imported module: x'));
        expect(await i18n.loadStartCatalog()).toBe(true);
        expect(i18n.getLanguage()).toBe('en');
        expect(warn).toHaveBeenCalled();
        expect(localStorage.getItem(LANGUAGE_STORAGE_KEY)).toBe('uk');
    });

    it('a start catalog that arrives paints the page in its language', async () => {
        localStorage.setItem(LANGUAGE_STORAGE_KEY, 'uk');
        const {i18n, reload} = await freshI18n(true);
        expect(await i18n.loadStartCatalog()).toBe(true);
        expect(i18n.catalogLoaded('uk')).toBe(true);
        expect(i18n.getLanguage()).toBe('uk');
        expect(reload).not.toHaveBeenCalled();
    });
});
