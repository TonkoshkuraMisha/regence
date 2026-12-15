// The finished arena's podium (task 33.7): the winner stands in the middle, every prize winner's numbers are shown, the
// tournament summary is read from the server, and the score line marks the doubled ("fire") games.

import {render, screen, within} from '@testing-library/react';
import {describe, expect, it} from 'vitest';
import {ArenaPodium, ScoreLine} from '../ArenaPodium';
import type {ArenaStanding, ArenaSummary} from '../../../services/arenas';

const row = (place: number, username: string, games: number, wins: number, berserks: number): ArenaStanding => ({
    place, username, score: 10 - place, games, wins, fire: false, rating: 1500, performance: 1600 - place, berserks,
    sheet: [2, 2, 4],
});

const STANDINGS = [row(1, 'Gold', 14, 12, 0), row(2, 'Silver', 13, 10, 4), row(3, 'Bronze', 10, 9, 3), row(4, 'Fourth', 8, 2, 0)];
const SUMMARY: ArenaSummary = {players: 42, average_rating: 1817, games: 1050, moves: 70039, white_wins: 50, black_wins: 48,
    draws: 2, berserk_rate: 7};

describe('ArenaPodium', () => {
    it('puts the winner in the middle with the prize winners numbers', () => {
        render(<ArenaPodium standings={STANDINGS} summary={SUMMARY}/>);
        const stand = screen.getByTestId('arena-podium');
        const columns = within(stand).getAllByTestId(/^arena-podium-\d$/).map((el) => el.getAttribute('data-testid'));
        expect(columns).toEqual(['arena-podium-2', 'arena-podium-1', 'arena-podium-3']);
        const gold = screen.getByTestId('arena-podium-1');
        expect(gold).toHaveTextContent('Gold');
        expect(gold).toHaveTextContent('86%');   // 12 wins of 14
        expect(screen.getByTestId('arena-podium-2')).toHaveTextContent('31%');   // berserk 4 of 13
        expect(stand).not.toHaveTextContent('Fourth');
    });

    it('a house bot never stands on the podium, the people move up (task 39.48)', () => {
        const bot = {...row(1, 'HouseBot', 20, 18, 0), place: null, bot: true};
        render(<ArenaPodium standings={[bot, ...STANDINGS]} summary={SUMMARY}/>);
        const stand = screen.getByTestId('arena-podium');
        expect(stand).not.toHaveTextContent('HouseBot');
        expect(screen.getByTestId('arena-podium-1')).toHaveTextContent('Gold');
    });

    it('shows the tournament summary from the server', () => {
        render(<ArenaPodium standings={STANDINGS} summary={SUMMARY}/>);
        const summary = screen.getByTestId('arena-summary');
        for (const text of ['Players', '42', '1817', '1050', '70039', 'White wins', '50%', '48%', '2%', '7%']) {
            expect(summary).toHaveTextContent(text);
        }
    });

    it('counts the shares over the games played, not the byes (task 39.19)', () => {
        const withBye = {...row(1, 'Gold', 5, 3, 1), bye_points: [2]};   // 4 games and one bye
        render(<ArenaPodium standings={[withBye]} summary={SUMMARY}/>);
        const gold = screen.getByTestId('arena-podium-1');
        expect(gold).toHaveTextContent('75%');   // 3 wins of 4 games
        expect(gold).toHaveTextContent('25%');   // berserk 1 of 4
    });

    it('marks a doubled draw by the server marks and shows a bye apart (task 39.19)', () => {
        render(<ScoreLine sheet={[2, 2, 0]} fire={[true, false, false]} byes={[2]}/>);
        const line = screen.getByTestId('arena-score-line');
        const games = Array.from(line.querySelectorAll('span')).filter((s) => !s.dataset.testid);
        expect(games.map((d) => d.className.includes('text-orange-400'))).toEqual([true, false, false]);
        const bye = screen.getByTestId('arena-score-bye');
        expect(bye).toHaveTextContent('2');
        expect(bye.getAttribute('aria-label')).toMatch(/bye/i);
    });

    it('marks the doubled games in the score line', () => {
        render(<ScoreLine sheet={[2, 0, 4, 5, 1]}/>);
        const digits = Array.from(screen.getByTestId('arena-score-line').querySelectorAll('span'));
        expect(digits.map((d) => d.textContent)).toEqual(['2', '0', '4', '5', '1']);
        expect(digits.map((d) => d.className.includes('text-orange-400'))).toEqual([false, false, true, true, false]);
    });
});
