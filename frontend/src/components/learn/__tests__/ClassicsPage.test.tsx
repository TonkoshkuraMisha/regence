// Master games (task 14.7): the list, the intro text, the mentor's comment, the "what would you play?" stop.

import {fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, describe, expect, it, vi} from 'vitest';
import game from '../../../content/classics/botvinnik-tal-1961.json';
import {ClassicGamePage, ClassicsPage} from '../ClassicsPage';
import {playMove} from '../../../test/boardMoves';
import {classicLink} from '../../../content/classics';
import {clearToken, setToken} from '../../../services/authToken';


function renderAt(path: string) {
    return render(
        <MemoryRouter initialEntries={[path]}>
            <Routes>
                <Route path="/learn/classics" element={<ClassicsPage/>}/>
                <Route path="/learn/classics/:gameId" element={<ClassicGamePage/>}/>
            </Routes>
        </MemoryRouter>,
    );
}

afterEach(() => {
    vi.unstubAllGlobals();
    clearToken();
});

describe('Master games', () => {
    it('a list of fifty-five games', async () => {
        renderAt('/learn/classics');
        expect(await screen.findByTestId('classic-botvinnik-tal-1961')).toHaveTextContent('Botvinnik');
        expect(screen.getAllByTestId(/^classic-[a-z]/)).toHaveLength(55);
    });

    it('the collection has a part per century, in order, each game in the part of its year (task 48.31)', async () => {
        renderAt('/learn/classics');
        await screen.findByTestId('classic-botvinnik-tal-1961');
        const parts = screen.getAllByTestId(/^classics-century/);
        expect(parts.map((part) => part.getAttribute('data-testid'))).toEqual(['classics-century19', 'classics-century20', 'classics-century21']);
        expect(within(parts[0]).getByRole('heading', {level: 2})).toHaveTextContent('The 19th century');
        expect(within(parts[0]).getByTestId('classic-steinitz-chigorin-1889')).toBeInTheDocument();
        expect(within(parts[1]).getByTestId('classic-botvinnik-tal-1961')).toBeInTheDocument();
        expect(within(parts[2]).getByTestId('classic-carlsen-vachier-lagrave-2019')).toBeInTheDocument();
        // A guest sees the number of games of a part, not a bar of progress.
        expect(within(parts[0]).getByText('4 games')).toBeInTheDocument();
        expect(screen.queryByRole('progressbar')).toBeNull();
        // The intro names no number: the collection grew from 45 to 55 games and the text said "Forty-five".
        expect(screen.getByTestId('classics-page')).not.toHaveTextContent(/forty|\b45\b/i);
    });

    it('a game card: its first stop from the side to move, the players, event, year and result, the stops, the action', async () => {
        renderAt('/learn/classics');
        const card = await screen.findByTestId('classic-carlsen-vachier-lagrave-2019');
        expect(card).toHaveAttribute('href', '/learn/classics/carlsen-vachier-lagrave-2019');
        expect(within(card).getByTestId('mini-diagram')).toHaveAttribute('data-orientation', 'black');  // the first stop is Black's move
        expect(within(card).getByRole('heading', {level: 3})).toHaveTextContent('Carlsen,M — Vachier Lagrave,M');
        expect(within(card).getByTestId('position-card-caption')).toHaveTextContent('11th London Classic 2019, 2019 · 0-1');
        expect(card).toHaveTextContent('4 stops: what would you play?');
        expect(within(card).getByTestId('position-card-action')).toHaveTextContent('Start');
        expect(within(screen.getByTestId('classic-botvinnik-tal-1961')).getByTestId('mini-diagram')).toHaveAttribute('data-orientation', 'white');
    });

    it('signed in: a part has the bar of the games played to the end; such a game says Completed and Go through again', async () => {
        setToken('jwt');
        vi.stubGlobal('fetch', vi.fn(async () => ({
            ok: true, status: 200,
            json: async () => [{lesson_id: 'classics-botvinnik-tal-1961', step: 0, steps_total: 1, completed: true, exam_score: null, exam_total: null}],
        }) as Response));
        renderAt('/learn/classics');
        const card = await screen.findByTestId('classic-botvinnik-tal-1961');
        await waitFor(() => expect(within(card).getByTestId('position-card-action')).toHaveTextContent('Go through again'));
        expect(within(card).getByText('Completed')).toBeInTheDocument();
        const twentieth = screen.getByTestId('classics-century20');
        expect(within(twentieth).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '1');
        expect(within(twentieth).getByText('1 / 40')).toBeInTheDocument();
        expect(within(screen.getByTestId('classics-century19')).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '0');
    });

    it('the intro text, then a stop before the key move and points for the master\'s move', async () => {
        renderAt('/learn/classics/botvinnik-tal-1961');
        expect(await screen.findByTestId('classic-intro')).toHaveTextContent('Nimzo-Indian Defence');
        const stop = game.stops[0];
        const moves = within(screen.getByTestId('classic-moves')).getAllByRole('button');
        fireEvent.click(moves[stop.ply - 1]);
        fireEvent.click(screen.getByRole('button', {name: 'Move forward'}));
        expect(screen.getByTestId('classic-stop')).toHaveTextContent('What would you play as White?');
        await playMove(stop.move.slice(0, 2), stop.move.slice(2, 4));
        expect(screen.getByTestId('classic-stop-score')).toHaveTextContent('Points: 100 of 100');
        fireEvent.click(screen.getByTestId('classic-stop-continue'));
        expect(screen.queryByTestId('classic-stop')).toBeNull();
        expect(screen.getByTestId('classic-stop-total')).toHaveTextContent('100 of 100');
    });

    it('the intro stays after the first move: the board never shifts under the eyes', async () => {
        renderAt('/learn/classics/botvinnik-tal-1961');
        const intro = await screen.findByTestId('classic-intro');
        fireEvent.click(screen.getByTestId('classic-stops-toggle'));
        fireEvent.click(screen.getByRole('button', {name: 'Move forward'}));
        expect(screen.getByTestId('classic-intro')).toBe(intro);
        // Beside the board, not above it: on the main board shell (task 48.40) the story is the left column and the
        // moves the right one, neither of them in the board's column.
        expect(screen.getByTestId('main-board-left')).toContainElement(intro);
        expect(screen.getByTestId('board-column')).not.toContainElement(intro);
        expect(screen.getByTestId('main-board-right')).toContainElement(screen.getByTestId('classic-moves'));
    });

    it('without stops a move goes through at once', async () => {
        renderAt('/learn/classics/botvinnik-tal-1961');
        await screen.findByTestId('classic-intro');
        fireEvent.click(screen.getByTestId('classic-stops-toggle'));
        const moves = within(screen.getByTestId('classic-moves')).getAllByRole('button');
        fireEvent.click(moves[game.stops[0].ply - 1]);
        fireEvent.click(screen.getByRole('button', {name: 'Move forward'}));
        expect(screen.queryByTestId('classic-stop')).toBeNull();
    });

    it('a demonstration link (Big course "demo" step) opens the game without stops', async () => {
        renderAt(classicLink('botvinnik-tal-1961', {demo: true}));
        await screen.findByTestId('classic-intro');
        expect(screen.getByTestId('classic-stops-toggle')).not.toBeChecked();
        const moves = within(screen.getByTestId('classic-moves')).getAllByRole('button');
        fireEvent.click(moves[game.stops[0].ply - 1]);
        fireEvent.click(screen.getByRole('button', {name: 'Move forward'}));
        expect(screen.queryByTestId('classic-stop')).toBeNull();
    });

    it('the keyboard pages through the game like the buttons: ← → ↑ ↓ Home End', async () => {
        renderAt('/learn/classics/botvinnik-tal-1961');
        await screen.findByTestId('classic-intro');
        fireEvent.click(screen.getByTestId('classic-stops-toggle'));
        const moves = () => within(screen.getByTestId('classic-moves')).getAllByRole('button');
        const active = () => moves().findIndex((b) => b.className.includes('bg-amber-700'));

        for (let i = 0; i < 3; i++) fireEvent.keyDown(window, {key: 'ArrowRight'});
        expect(active()).toBe(2);
        fireEvent.keyDown(window, {key: 'ArrowLeft'});
        expect(active()).toBe(1);
        fireEvent.keyDown(window, {key: 'End'});
        expect(active()).toBe(moves().length - 1);
        fireEvent.keyDown(window, {key: 'ArrowUp'});
        expect(active()).toBe(-1);
        fireEvent.keyDown(window, {key: 'ArrowDown'});
        expect(active()).toBe(moves().length - 1);
    });
});
