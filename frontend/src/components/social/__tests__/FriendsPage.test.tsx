// "Friends" (task 44.13): the players one follows from GET /social/following, a name filter, "friends" on a mutual
// follow, the avatar, one's personal score against each player (owner's look 27.12), a profile link, and "Challenge" that goes to the game hall with the challenge intent (the hall then asks the
// terms, 44.14); an empty list and a failed load say so.

import {fireEvent, render, screen, within} from '@testing-library/react';
import {MemoryRouter, Route, Routes, useLocation} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {setToken} from '../../../services/authToken';
import {setLanguage} from '../../../i18n';
import {FriendsPage} from '../FriendsPage';

const card = (username: string, friend: boolean) =>
    ({username, online: false, blitz_rating: 1500, rapid_rating: 1600, friend});

function stubFetch(answer: () => {ok: boolean; body: unknown}) {
    const fetchMock = vi.fn(async (url: string) => {
        const {ok, body} = String(url).includes('/social/following') ? answer() : {ok: true, body: {}};
        return {ok, status: ok ? 200 : 500, json: async () => body} as Response;
    });
    vi.stubGlobal('fetch', fetchMock);
    return fetchMock;
}

/** Shows where "Challenge" led and with which route state. */
function Hall() {
    const location = useLocation();
    return <div data-testid="hall">{JSON.stringify(location.state)}</div>;
}

function renderPage() {
    return render(
        <MemoryRouter initialEntries={['/friends']}>
            <Routes>
                <Route path="/friends" element={<FriendsPage/>}/>
                <Route path="/" element={<Hall/>}/>
            </Routes>
        </MemoryRouter>,
    );
}

describe('FriendsPage', () => {
    beforeEach(() => {
        setLanguage('en');
        setToken('token');
    });
    afterEach(() => {
        vi.unstubAllGlobals();
        setToken(null);
    });

    it('lists the players one follows; "Challenge" goes to the hall with the challenge intent', async () => {
        stubFetch(() => ({ok: true, body: {players: [card('anna', true), card('boris', false)]}}));
        renderPage();
        const anna = await screen.findByTestId('friend-anna');
        expect(anna).toHaveTextContent('friends');
        expect(within(anna).getByRole('link', {name: /anna/})).toHaveAttribute('href', '/profile/anna');
        expect(screen.getByTestId('friend-boris')).not.toHaveTextContent('friends');

        fireEvent.click(screen.getByTestId('friend-challenge-boris'));
        expect(screen.getByTestId('hall')).toHaveTextContent('{"challenge":"boris"}');
    });

    it('each player has the avatar and one\'s personal score: +wins -losses =draws, the words on hover, none before a game', async () => {
        stubFetch(() => ({ok: true, body: {players: [
            {...card('anna', true), avatar: null, score: {wins: 3, draws: 10, losses: 2}},
            {...card('boris', false), score: {wins: 0, draws: 0, losses: 0}},
        ]}}));
        renderPage();
        const anna = await screen.findByTestId('friend-anna');
        expect(anna.querySelector('img')).not.toBeNull();
        const score = within(anna).getByTestId('friend-score');
        expect(score).toHaveTextContent('Score +3 -2 =10');
        expect(score).toHaveAttribute('title', 'Won 3, drawn 10, lost 2');
        expect(within(screen.getByTestId('friend-boris')).getByTestId('friend-score')).toHaveTextContent('no games yet');
    });

    it('the search filters by name, and says when no one matches', async () => {
        stubFetch(() => ({ok: true, body: {players: [card('anna', true), card('boris', false)]}}));
        renderPage();
        await screen.findByTestId('friend-anna');
        fireEvent.change(screen.getByTestId('friends-search'), {target: {value: 'BOR'}});
        expect(screen.queryByTestId('friend-anna')).toBeNull();
        expect(screen.getByTestId('friend-boris')).toBeInTheDocument();
        fireEvent.change(screen.getByTestId('friends-search'), {target: {value: 'zed'}});
        expect(screen.getByText('No one by that name among the players you follow.')).toBeInTheDocument();
    });

    it('nobody followed yet: a hint instead of an empty list', async () => {
        stubFetch(() => ({ok: true, body: {players: []}}));
        renderPage();
        expect(await screen.findByTestId('friends-empty')).toHaveTextContent('You follow nobody yet');
    });

    it('a failed load says so and retries', async () => {
        let failing = true;
        stubFetch(() => (failing ? {ok: false, body: {}} : {ok: true, body: {players: [card('anna', false)]}}));
        renderPage();
        const failed = await screen.findByTestId('load-failed');
        failing = false;
        fireEvent.click(within(failed).getByTestId('load-failed-retry'));
        expect(await screen.findByTestId('friend-anna')).toBeInTheDocument();
    });
});
