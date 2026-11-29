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
        const first = CHAMPIONS_LIST[0];
        expect(screen.getByTestId(`legend-${first.id}`)).toHaveTextContent(first.worldChampion ? 'World champion' : 'Career');
        fireEvent.click(screen.getByTestId(`legend-${first.id}`));
        expect(screen.getByTestId('where')).toHaveTextContent(`/champions/${first.id}`);
    });

    it('the masters of the past have a card of their own', () => {
        renderPage();
        fireEvent.click(screen.getByTestId('legends-masters'));
        expect(screen.getByTestId('where')).toHaveTextContent('/masters');
    });
});
