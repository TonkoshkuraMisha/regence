// Opening names in two languages (task 54.4): every position of the server's openings table has an ECO code and a name
// that translates whole into Ukrainian; the translation keeps the separators, raises the first letter, and falls back to
// the English name when a part is unknown or the dictionary cannot be fetched; the hook re-renders on arrival and on a
// language change.

import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {act, render, screen} from '@testing-library/react';
import {afterEach, beforeAll, describe, expect, it, vi} from 'vitest';
import {loadCatalog, setLanguage} from '../index';
import {
    OPENING_NAME_LOADERS,
    openingNameParts,
    translateOpeningName,
    useOpeningName,
    type OpeningNameDictionary,
} from '../openingNames';
import ukNames from '../../content/openingNamesUk.json';

const TABLE = join(__dirname, '..', '..', '..', '..', 'src', 'services', 'data', 'openings.tsv');

/** The table's rows as the server reads them: eco, name, epd, uci. */
function tableRows(): { eco: string; name: string }[] {
    const [header, ...lines] = readFileSync(TABLE, 'utf8').replace(/\r\n/g, '\n').trim().split('\n');
    const columns = header.split('\t');
    return lines.map((line) => {
        const cells = line.split('\t');
        return {eco: cells[columns.indexOf('eco')], name: cells[columns.indexOf('name')]};
    });
}

const UK: OpeningNameDictionary = ukNames;
/** Letters that exist only in Russian: yery, e-reverse, hard sign, yo. */
const RUSSIAN_ONLY = /[\u044B\u044D\u044A\u0451\u042B\u042D\u042A\u0401]/;
/** A Latin letter glued to a Cyrillic one: a look-alike typed by mistake. */
const MIXED_SCRIPT = /[\u0400-\u04FF][A-Za-z]|[A-Za-z][\u0400-\u04FF]/;

describe('the openings table in two languages', () => {
    const rows = tableRows();

    it('gives every position an ECO code and a name', () => {
        expect(rows.length).toBeGreaterThan(3000);
        const bad = rows.filter((row) => !/^[A-E]\d\d$/.test(row.eco) || !row.name);
        expect(bad).toEqual([]);
    });

    it('has a Ukrainian translation for every part of every name', () => {
        const missing = new Set(rows.flatMap((row) => openingNameParts(row.name)).filter((part) => !(part in UK)));
        expect([...missing]).toEqual([]);
        const untranslated = rows.filter((row) => translateOpeningName(row.name, UK) === row.name);
        expect(untranslated).toEqual([]);
    });

    it('keeps the dictionary free of empty, Russian-only and look-alike letters, and of parts no name uses', () => {
        const used = new Set(rows.flatMap((row) => openingNameParts(row.name)));
        const bad = Object.entries(UK).filter(([en, uk]) =>
            !uk.trim() || uk !== uk.trim() || RUSSIAN_ONLY.test(uk) || MIXED_SCRIPT.test(uk) || !used.has(en));
        expect(bad).toEqual([]);
    });
});

describe('translateOpeningName', () => {
    const dictionary: OpeningNameDictionary = {
        'Sicilian Defense': 'sicilian defence',
        'Najdorf Variation': 'najdorf line',
        'English Attack': 'english attack',
    };

    it('translates part by part, keeps the separators and raises the first letter', () => {
        expect(translateOpeningName('Sicilian Defense: Najdorf Variation, English Attack', dictionary))
            .toBe('Sicilian defence: najdorf line, english attack');
    });

    it('keeps the English name whole when one part is unknown', () => {
        expect(translateOpeningName('Sicilian Defense: Dragon Variation', dictionary)).toBe('Sicilian Defense: Dragon Variation');
    });

    it('keeps the English name without a dictionary and leaves an empty name empty', () => {
        expect(translateOpeningName('Sicilian Defense', undefined)).toBe('Sicilian Defense');
        expect(translateOpeningName('', dictionary)).toBe('');
    });
});

function Name({name}: { name: string }) {
    const openingName = useOpeningName();
    return <span data-testid="name">{openingName(name)}</span>;
}

describe('useOpeningName', () => {
    const original = OPENING_NAME_LOADERS.uk;

    beforeAll(async () => {
        await loadCatalog('uk');
    });

    afterEach(() => {
        OPENING_NAME_LOADERS.uk = original;
        setLanguage('en', {persist: false});
        vi.restoreAllMocks();
    });

    it('shows the English name when the dictionary cannot be fetched', async () => {
        vi.spyOn(console, 'warn').mockImplementation(() => undefined);
        OPENING_NAME_LOADERS.uk = () => Promise.reject(new Error('offline'));
        setLanguage('uk', {persist: false});
        render(<Name name="Sicilian Defense"/>);
        await act(async () => undefined);
        expect(screen.getByTestId('name')).toHaveTextContent('Sicilian Defense');
        expect(console.warn).toHaveBeenCalled();
    });

    it('shows English first, the translation once the dictionary arrives, and English again after switching back', async () => {
        OPENING_NAME_LOADERS.uk = () => Promise.resolve({'Sicilian Defense': 'test sicilian'});
        render(<Name name="Sicilian Defense"/>);
        expect(screen.getByTestId('name')).toHaveTextContent('Sicilian Defense');
        await act(async () => setLanguage('uk', {persist: false}));
        expect(screen.getByTestId('name')).toHaveTextContent('Test sicilian');
        await act(async () => setLanguage('en', {persist: false}));
        expect(screen.getByTestId('name')).toHaveTextContent('Sicilian Defense');
    });
});
