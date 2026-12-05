// Lazy language catalogs (task 36.13): English is always there; another catalog that is not loaded yet gives English,
// not a "missing" report; choosing that language fetches the catalog first and switches only then, and a later choice
// wins over a catalog that arrives late.

import {afterEach, describe, expect, it} from 'vitest';
import {CATALOGS, catalogLoaded, getLanguage, loadCatalog, setLanguage, translate} from '..';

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
