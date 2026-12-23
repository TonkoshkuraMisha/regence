// The boards of a conference match (MatchBoards, task 33.6) carry the players' status dots (task 44.1), mirrored: before
// the home name, after the guest's; a child the viewer may not see keeps the row and gets none.

import {render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {MatchBoards} from '../ConferenceMatches';
import type {MatchDetail} from '../../../services/arenas';
import {answerPresence, forgetPresence} from '../../../test/presence';

const seat = (username: string | null, score: number, hidden = false) => ({username, rating: 1500, score, ...(hidden ? {hidden} : {})});
const MATCH: MatchDetail = {
    home: 'central', guest: 'western', home_score: 1, guest_score: 0, home_players: 2, guest_players: 2, entry_open: false,
    boards: [{board: 1, home: seat('misha', 1), guest: seat('magnus', 0)}, {board: 2, home: seat(null, 0, true), guest: seat('olga', 0)}],
};

afterEach(forgetPresence);

describe('MatchBoards: status dots (task 44.1)', () => {
    it('the players carry the status dot, mirrored; a hidden child none', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => ({})}) as Response));
        answerPresence({misha: 'online', magnus: 'offline', olga: ['playing', 4]});
        render(<MemoryRouter><MatchBoards match={MATCH}/></MemoryRouter>);
        await vi.waitFor(() => expect(screen.getAllByTestId('presence-dot')).toHaveLength(3));

        // Mirrored: the dot opens the home name's box and closes the guest's.
        expect(screen.getByText('misha').firstElementChild).toHaveAttribute('data-status', 'online');
        expect(screen.getByText('magnus').lastElementChild).toHaveAttribute('data-status', 'offline');
        const second = screen.getByTestId('match-board-2');
        expect(second.querySelectorAll('[data-testid="presence-dot"]')).toHaveLength(1);
        expect(second.querySelector('[data-testid="presence-dot"]')).toHaveAttribute('data-status', 'playing');
        vi.unstubAllGlobals();
    });
});
