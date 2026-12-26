// The accessibility statement (task 49.6): what works, what does not yet, how to report a barrier, the review date and the
// links back. Its texts are content/accessibilityStatement.json, loaded with the page rather than in the shared catalogue
// (the first-load budget): every text has both languages and nothing else, and the labels it quotes follow the catalogues.

import {render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, describe, expect, it} from 'vitest';
import {AccessibilityPage} from '../AccessibilityPage';
import {setLanguage} from '../../i18n';
import {en} from '../../i18n/messages/en';
import {uk} from '../../i18n/messages/uk';
import statement from '../../content/accessibilityStatement.json';

const WORKS = ['keyboard', 'screenReader', 'blindfold', 'contrast', 'colour', 'motion', 'languages'];
const GAPS = ['charts', 'otherBoards', 'secondaryText', 'pointer'];
/** Any Cyrillic letter, and the letters only Russian has (yery, e-reverse, hard sign, yo). */
const ANY_CYRILLIC = /[\u0400-\u04FF]/;
const RUSSIAN_ONLY = /[\u044B\u044D\u044A\u0451\u042B\u042D\u042A\u0401]/;

/** The text of one item of the statement, by its id. */
function body(list: typeof statement.works, id: string) {
    const found = list.find((entry) => entry.id === id);
    if (!found) throw new Error(`no item ${id}`);
    return found.body;
}

/** Every {en, uk} text of the statement, with where it is. */
function texts(node: unknown, path = ''): Array<[string, Record<string, unknown>]> {
    if (Array.isArray(node)) return node.flatMap((entry, i) => texts(entry, `${path}[${i}]`));
    if (node === null || typeof node !== 'object') return [];
    const record = node as Record<string, unknown>;
    if ('en' in record) return [[path, record]];
    return Object.entries(record).flatMap(([key, value]) => key === 'id' ? [] : texts(value, `${path}.${key}`));
}

describe('accessibility page', () => {
    afterEach(() => setLanguage('en', {persist: false}));

    it('lists what works and what does not yet, how to report, the review date and the links back', () => {
        render(<MemoryRouter><AccessibilityPage/></MemoryRouter>);
        const page = screen.getByTestId('accessibility-page');
        for (const key of [...WORKS, ...GAPS]) expect(screen.getByTestId(`accessibility-${key}`)).toBeInTheDocument();
        expect(page.querySelectorAll('li')).toHaveLength(WORKS.length + GAPS.length);
        expect(page.textContent).toContain('WCAG 2.2 level AA');
        expect(page.textContent).toContain('Report a problem');
        expect(screen.getByTestId('accessibility-reviewed')).toHaveTextContent('26 December 2026');
        expect(screen.getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual(['/help', '/about']);
    });

    it('reads in the reader\'s language', () => {
        setLanguage('uk', {persist: false});
        render(<MemoryRouter><AccessibilityPage/></MemoryRouter>);
        expect(screen.getByRole('heading', {level: 1})).toHaveTextContent('Доступність');
        expect(screen.getByTestId('accessibility-reviewed')).toHaveTextContent('26 грудня 2026');
    });

    it('the items, in the order the page shows them; every text in both languages and in no other', () => {
        expect(statement.works.map((entry) => entry.id)).toEqual(WORKS);
        expect(statement.gaps.map((entry) => entry.id)).toEqual(GAPS);
        const all = texts(statement);
        expect(all.length).toBe(9 + 2 * (WORKS.length + GAPS.length));
        for (const [where, text] of all) {
            expect(Object.keys(text).sort(), where).toEqual(['en', 'uk']);
            for (const language of ['en', 'uk']) {
                expect(String(text[language]).trim(), `${where}.${language}`).not.toBe('');
                // The page formats nothing: a {placeholder} would reach the reader as it is.
                expect(String(text[language]), `${where}.${language}`).not.toMatch(/\{\w+\}/);
            }
            // Each in its own alphabet, as the catalogues (i18n/__tests__/alphabet.test.ts): no Cyrillic in English, none
            // of the letters only Russian has in Ukrainian (escapes, so this file holds none of them).
            expect(ANY_CYRILLIC.test(String(text.en)), `${where}.en`).toBe(false);
            expect(RUSSIAN_ONLY.test(String(text.uk)), `${where}.uk`).toBe(false);
        }
    });

    it('names the controls by the labels the site shows', () => {
        // The statement quotes interface labels: keep it in step with them.
        expect(body(statement.works, 'screenReader').en).toContain(`“${en.a11y.describe}”`);
        expect(body(statement.works, 'screenReader').uk).toContain(`«${uk.a11y.describe}»`);
        const blindfold = body(statement.works, 'blindfold');
        expect(blindfold.en).toContain(`“${en.blindfold.levels.full}”`);
        expect(blindfold.uk).toContain(`«${uk.blindfold.levels.full}»`);
        expect(blindfold.en).toContain(`“${en.blindfold.levels.own}”`);
        expect(blindfold.uk).toContain(`«${uk.blindfold.levels.own}»`);
        // The peek button reads "Peek (3 s)": the statement quotes its word without the time.
        const peekWord = (label: string) => label.replace(/\s*\(.*\)$/, '');
        expect(blindfold.en).toContain(`“${peekWord(en.blindfold.peek)}”`);
        expect(blindfold.uk).toContain(`«${peekWord(uk.blindfold.peek)}»`);
        expect(statement.reportBody.en).toContain(`“${en.nav.reportProblem}”`);
        expect(statement.reportBody.uk).toContain(`«${uk.nav.reportProblem}»`);
        expect(body(statement.works, 'contrast').en).toContain(`“${en.settings.siteSkins.contrast}”`);
        expect(body(statement.works, 'contrast').uk).toContain(`«${uk.settings.siteSkins.contrast}»`);
        expect(body(statement.gaps, 'otherBoards').en).toContain(`“${en.coachMode.auxTitle}”`);
        expect(body(statement.gaps, 'otherBoards').uk).toContain(`«${uk.coachMode.auxTitle}»`);
    });
});
