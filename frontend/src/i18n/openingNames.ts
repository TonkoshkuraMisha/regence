// --- FILE: frontend/src/i18n/openingNames.ts ---
// Opening names in the reader's language (task 54.4). The names come from the open chess-openings table (CC0) that the
// server carries (src/services/data/openings.tsv) and sends in English, the original. Another language builds its name
// here from a dictionary of the names' parts (Ukrainian: content/openingNamesUk.json): a name is split at ": " and ", "
// (family: variation, subvariation), each part is looked up and the first letter is raised. A name with any part the
// dictionary lacks (a free PGN tag of a library game, a row a later table refresh adds) stays English whole: a
// half-translated name reads worse than the original. The test openingNames.test.ts holds every name of the table to a
// full translation. Each dictionary is its own chunk, fetched the first time a reader of that language sees a name (the
// first-load budget, task 36.6); until it arrives, and if it fails, the English name shows.

import {useCallback, useEffect, useSyncExternalStore} from 'react';
import {getLanguage, subscribeLanguage, type Language} from './index';
import {quietFailure} from '../services/failures';

/** A dictionary of name parts: the English part as the table writes it -> the part in the language, in natural case. */
export type OpeningNameDictionary = Readonly<Record<string, string>>;

/** Where a name breaks into parts: "Sicilian Defense: Najdorf Variation, English Attack". */
const PART_SEPARATOR = /(: |, )/;

/** How each non-English dictionary is fetched (English is the original and needs none); a new language adds a line. */
export const OPENING_NAME_LOADERS: Partial<Record<Language, () => Promise<OpeningNameDictionary>>> = {
    uk: () => import('../content/openingNamesUk.json').then((module) => module.default as OpeningNameDictionary),
};

const dictionaries: Partial<Record<Language, OpeningNameDictionary>> = {};
const pending = new Set<Language>();
const listeners = new Set<() => void>();

/** The parts of a name without the separators. */
export function openingNameParts(name: string): string[] {
    return name.split(PART_SEPARATOR).filter((_piece, index) => index % 2 === 0);
}

/** A name in the dictionary's language, or the English name itself when there is no dictionary or a part is missing. */
export function translateOpeningName(name: string, dictionary: OpeningNameDictionary | undefined): string {
    if (!dictionary || !name) return name;
    const pieces = name.split(PART_SEPARATOR);
    const translated: string[] = [];
    for (const [index, piece] of pieces.entries()) {
        if (index % 2 === 1) {
            translated.push(piece);
            continue;
        }
        const part = dictionary[piece];
        if (part === undefined) return name;
        translated.push(part);
    }
    const text = translated.join('');
    return text.charAt(0).toLocaleUpperCase() + text.slice(1);
}

/** Fetch a language's dictionary once; a language without one (English) needs nothing. */
export async function loadOpeningNames(language: Language): Promise<void> {
    const loader = OPENING_NAME_LOADERS[language];
    if (!loader || dictionaries[language] || pending.has(language)) return;
    pending.add(language);
    try {
        dictionaries[language] = await loader();
        listeners.forEach((listener) => listener());
    } catch (err) {
        quietFailure('opening names dictionary')(err);
    } finally {
        pending.delete(language);
    }
}

function subscribe(listener: () => void): () => void {
    listeners.add(listener);
    const unsubscribeLanguage = subscribeLanguage(listener);
    return () => {
        listeners.delete(listener);
        unsubscribeLanguage();
    };
}

/** The dictionary of the current language, once loaded (undefined for English and while it loads). */
function currentDictionary(): OpeningNameDictionary | undefined {
    return dictionaries[getLanguage()];
}

/**
 * A function that gives an opening name in the current language; it fetches the language's dictionary on first use
 * and re-renders the component when it arrives or the language changes.
 */
export function useOpeningName(): (name: string) => string {
    const dictionary = useSyncExternalStore(subscribe, currentDictionary, currentDictionary);
    const language = useSyncExternalStore(subscribeLanguage, getLanguage, getLanguage);
    useEffect(() => {
        void loadOpeningNames(language);
    }, [language]);
    return useCallback((name: string) => translateOpeningName(name, dictionary), [dictionary]);
}
