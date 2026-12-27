// The glossary page and the lesson's terms box (task 53.15): the parts, the alphabetical order in the reader's language,
// the places that teach a term, the address that marks a term, and a term opened in place inside a lesson.

import {fireEvent, render, screen, within} from '@testing-library/react';
import {MemoryRouter, Route, Routes, useLocation} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {setLanguage} from '../../../i18n';
import {GlossaryPage} from '../GlossaryPage';
import {LessonTerms} from '../LessonTerms';

function Where() {
    const location = useLocation();
    return <div data-testid="where">{location.pathname + location.hash}</div>;
}

function openAt(path: string, ui = <GlossaryPage/>) {
    return render(
        <MemoryRouter initialEntries={[path]}>
            <Routes>
                <Route path="*" element={<>{ui}<Where/></>}/>
            </Routes>
        </MemoryRouter>,
    );
}

/** The names of a part's terms in the order shown. */
const namesIn = (group: string) => within(screen.getByTestId(`glossary-part-${group}`)).getAllByRole('term').map((node) => node.textContent);

const scrolled = vi.fn();

beforeEach(() => {
    setLanguage('en', {persist: false});
    Element.prototype.scrollIntoView = scrolled;
});
afterEach(() => {
    scrolled.mockReset();
    setLanguage('en', {persist: false});
});

describe('The glossary page', () => {
    it('stands the terms in four parts, each in alphabetical order', () => {
        openAt('/learn/glossary');
        for (const group of ['rules', 'tactics', 'strategy', 'endgame']) {
            const names = namesIn(group);
            expect(names.length).toBeGreaterThan(5);
            expect(names).toEqual([...names].sort((a, b) => a!.localeCompare(b!, 'en')));
        }
        expect(namesIn('rules')).toContain('Castling');
        expect(screen.getByTestId('glossary-part-link-endgame')).toHaveAttribute('href', '#part-endgame');
    });

    it('explains a term and links the lessons and basics sections that teach it', () => {
        openAt('/learn/glossary');
        const pin = screen.getByTestId('glossary-term-pin');
        expect(pin).toHaveTextContent('A pin is an attack on a piece that shields a more valuable piece behind it.');
        expect(within(pin).getByRole('link', {name: 'The pin'})).toHaveAttribute('href', '/learn/tactics-pin');
        const castling = screen.getByTestId('glossary-term-castling');
        expect(within(castling).getByRole('link', {name: 'Chess basics: Special moves'})).toHaveAttribute('href', '/learn/basics/special');
        // A term no lesson teaches yet has no "Learn it" line.
        expect(screen.queryByTestId('glossary-places-doubled_pawns')).toBeNull();
        expect(screen.getByTestId('glossary-term-doubled_pawns')).toHaveTextContent('Doubled pawns');
    });

    it('sorts by the Ukrainian names in Ukrainian', () => {
        setLanguage('uk', {persist: false});
        openAt('/learn/glossary');
        const names = namesIn('rules');
        expect(names).toEqual([...names].sort((a, b) => a!.localeCompare(b!, 'uk')));
        expect(names[0]).toBe('Взяття на проході');
        expect(screen.getByTestId('glossary-term-exchange')).toHaveTextContent('Якість');
    });

    it('marks the term the address names and scrolls to it', () => {
        openAt('/learn/glossary#term-zugzwang');
        const zugzwang = screen.getByTestId('glossary-term-zugzwang');
        expect(zugzwang).toHaveAttribute('aria-current', 'true');
        expect(scrolled.mock.contexts).toContain(zugzwang);
        expect(screen.getByTestId('glossary-term-opposition')).not.toHaveAttribute('aria-current');
    });

    it('a malformed address neither breaks the page nor marks a term', () => {
        openAt('/learn/glossary#100%');
        expect(screen.getByTestId('glossary-page')).toBeInTheDocument();
        expect(document.querySelector('[aria-current="true"]')).toBeNull();
    });

    it('defines a blockade and promotion in words of their own, not with the puzzle advice', () => {
        openAt('/learn/glossary');
        expect(screen.getByTestId('glossary-term-blockade')).toHaveTextContent(/^BlockadeA blockade is a piece standing on the square in front of an enemy pawn/);
        expect(screen.getByTestId('glossary-term-promotion')).toHaveTextContent('a queen, a rook, a bishop or a knight');
    });
});

describe('The terms of a lesson', () => {
    it('opens a term in place and links it in the glossary', () => {
        openAt('/learn/tactics-pin', <LessonTerms lessonId="tactics-pin"/>);
        const pin = screen.getByTestId('lesson-term-pin');
        expect(pin).not.toHaveAttribute('open');
        fireEvent.click(within(pin).getByText('Pin'));
        expect(pin).toHaveAttribute('open');
        expect(pin).toHaveTextContent('A pinned piece is a weak defender and a good target.');
        fireEvent.click(within(pin).getByRole('link', {name: 'Open in the glossary'}));
        expect(screen.getByTestId('where')).toHaveTextContent('/learn/glossary#term-pin');
    });

    it('draws nothing for a lesson no term names', () => {
        openAt('/learn/calc-blindfold', <LessonTerms lessonId="calc-blindfold"/>);
        expect(screen.queryByTestId('lesson-terms')).toBeNull();
    });
});
