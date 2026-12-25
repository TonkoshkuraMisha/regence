// The glossary of chess terms (task 53.15): every row has its texts in both catalogues and leads to places that exist.

import {describe, expect, it} from 'vitest';
import {CHESS_TERMS, OWN_TERM_TEXTS, TERM_GROUPS, termTexts, termsOfLesson} from '../glossary';
import {lessonById} from '../lessons';
import {sectionById} from '../basics/levels';
import {en} from '../../i18n/messages/en';
import {uk} from '../../i18n/messages/uk';

/** The catalogue text at a dotted key, or undefined. */
function textAt(catalogue: object, key: string): unknown {
    return key.split('.').reduce<unknown>((node, part) => (node as Record<string, unknown> | undefined)?.[part], catalogue);
}

describe('the glossary of chess terms', () => {
    it('has each term once, and every part has terms', () => {
        const ids = CHESS_TERMS.map((term) => term.id);
        expect(new Set(ids).size).toBe(ids.length);
        for (const group of TERM_GROUPS) expect(CHESS_TERMS.some((term) => term.group === group)).toBe(true);
    });

    it('has a name and an explanation for every term in both languages', () => {
        const missing = (['en', 'uk'] as const).flatMap((language) => {
            const catalogue = language === 'en' ? en : uk;
            const t = (key: string) => {
                const text = textAt(catalogue, key);
                return typeof text === 'string' ? text : '';
            };
            return CHESS_TERMS.flatMap((term) => Object.entries(termTexts(term, t, language))
                .filter(([, text]) => typeof text !== 'string' || text.trim() === '')
                .map(([field]) => `${language}: ${term.id}.${field}`));
        });
        expect(missing).toEqual([]);
    });

    it('takes a theme term from the puzzle themes and keeps its own texts only for the others', () => {
        const asked: string[] = [];
        const t = (key: string) => {
            asked.push(key);
            return key;
        };
        expect(termTexts(CHESS_TERMS.find((term) => term.id === 'pin')!, t, 'en')).toEqual({name: 'themes.pin.name', text: 'themes.pin.explain'});
        expect(termTexts(CHESS_TERMS.find((term) => term.id === 'castling')!, t, 'uk')).toEqual({
            name: 'Рокіровка', text: OWN_TERM_TEXTS.castling.text.uk,
        });
        expect(asked).toEqual(['themes.pin.name', 'themes.pin.explain']);
        // No own texts are left without a term, and no theme term has own texts that would never show.
        const own = CHESS_TERMS.filter((term) => !term.theme).map((term) => term.id);
        expect(Object.keys(OWN_TERM_TEXTS).sort()).toEqual(own.sort());
    });

    it('leads only to lessons and basics sections that exist', () => {
        const broken = CHESS_TERMS.flatMap((term) => [
            ...(term.lessons ?? []).filter((id) => !lessonById(id)).map((id) => `${term.id} -> lesson ${id}`),
            ...(term.basics ?? []).filter((id) => !sectionById(id)).map((id) => `${term.id} -> basics ${id}`),
        ]);
        expect(broken).toEqual([]);
    });

    it('finds the terms a lesson teaches, and none for a lesson no term names', () => {
        expect(termsOfLesson('tactics-pin').map((term) => term.id)).toEqual(['pin']);
        expect(termsOfLesson('endgame-passed-pawn').map((term) => term.id)).toEqual(['passed_pawn']);
        expect(termsOfLesson('calc-blindfold')).toEqual([]);
    });
});
