// "Chess legends" page (LegendsPage): every champion of config/champions.ts is a card leading to their games, with the
// years of the title or of the career; the masters of the past have their own card.

import {fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter, Route, Routes, useLocation} from 'react-router-dom';
import {describe, expect, it} from 'vitest';
import {LegendsPage} from '../LegendsPage';
import {CHAMPIONS_LIST} from '../../../config/champions';

function Where() {
    return <p data-testid="where">{useLocation().pathname}</p>;
}

function renderPage() {
    render(
        <MemoryRouter initialEntries={['/champions']}>
            <Routes>
                <Route path="/champions" element={<LegendsPage/>}/>
                <Route path="*" element={<Where/>}/>
            </Routes>
        </MemoryRouter>,
    );
}

describe('LegendsPage', () => {
    it('lists every champion with the years and leads to their games', () => {
        renderPage();
        expect(screen.getByRole('heading', {level: 1})).toHaveTextContent('Chess legends');
        for (const champ of CHAMPIONS_LIST) {
            expect(screen.getByTestId(`legend-${champ.id}`)).toHaveTextContent(champ.name);
        }
        expect(screen.getByTestId('legend-Sindarov')).toHaveTextContent('World champion • 2026–present');
        expect(screen.getByTestId('legend-Ding')).toHaveTextContent('World champion • 2023–2024');
        expect(screen.getByTestId('legend-Ponomariov')).toHaveTextContent('FIDE world champion • 2002–2004');
        expect(screen.getByTestId('legend-Bogoljubow')).toHaveTextContent('Title challenger • 1929, 1934');
        expect(screen.getByTestId('legend-Keres')).toHaveTextContent('Career • 1935–1975');
        const first = CHAMPIONS_LIST[0];
        fireEvent.click(screen.getByTestId(`legend-${first.id}`));
        expect(screen.getByTestId('where')).toHaveTextContent(`/champions/${first.id}`);
    });

    it('the masters of the past have a card of their own', () => {
        renderPage();
        fireEvent.click(screen.getByTestId('legends-masters'));
        expect(screen.getByTestId('where')).toHaveTextContent('/masters');
    });
});
