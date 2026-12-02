// Figurine notation (task 36.9): the rule (the leading piece letter and a promotion piece become figurines, pawn moves
// and castling stay), the choice in Settings, and the move list following it at once.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it} from 'vitest';
import {displaySan, getNotationStyle, setNotationStyle} from '../notation';
import {NotationSection} from '../../components/settings/NotationSection';
import {MoveList} from '../../components/gameViewer/MoveList';

afterEach(() => {
    act(() => setNotationStyle('letters'));
    localStorage.clear();
});

describe('displaySan', () => {
    it('writes pieces as figurines and leaves pawns and castling', () => {
        expect(displaySan('Nxf3+', 'figurines')).toBe('♘xf3+');
        expect(displaySan('e8=Q#', 'figurines')).toBe('e8=♕#');
        expect(displaySan('O-O-O', 'figurines')).toBe('O-O-O');
        expect(displaySan('exd5', 'figurines')).toBe('exd5');
        expect(displaySan('Nf3', 'letters')).toBe('Nf3');
    });
});

describe('the choice', () => {
    it('Settings stores it and a move list follows at once', () => {
        render(<>
            <NotationSection sectionClass="" headingClass="" optionClass={() => ''}/>
            <MoveList pairs={[{moveNumber: 1, white: 'Nf3', black: 'd5', whiteIndex: 0, blackIndex: 1}]} viewIndex={-1}
                      personalPlies={new Set()} scrollRef={{current: null}} onSelect={() => undefined}/>
        </>);
        expect(screen.getByText('Nf3')).toBeInTheDocument();
        fireEvent.click(screen.getByTestId('notation-figurines'));
        expect(getNotationStyle()).toBe('figurines');
        expect(screen.getByText('♘f3')).toBeInTheDocument();
        expect(screen.getByTestId('notation-figurines')).toHaveAttribute('aria-pressed', 'true');
    });
});
