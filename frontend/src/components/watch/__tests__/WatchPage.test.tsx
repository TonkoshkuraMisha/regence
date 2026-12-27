// "Watch" (task 16.3): the game of the day, running games and moving to spectator mode, games against bots (refreshed),
// an archive with filters, collections.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter, Route, Routes, useLocation} from 'react-router-dom';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {BOT_GAMES_POLL_MS, WatchPage} from '../WatchPage';
import {answerPresence, forgetPresence} from '../../../test/presence';

const GAME = {id: 5, white: 'Tal, Mikhail', black: 'Botvinnik, Mikhail', year: '1960', site: 'Moscow', result: '1-0', eco: 'B12'};

function stub(live: unknown[] = [], botGames: () => unknown[] = () => []) {
    const fetchMock = vi.fn(async (url: string) => {
        const u = String(url);
        const body = u.includes('/games/live') ? live
            : u.includes('/watch/bot-games') ? botGames()
            : u.includes('game-of-the-day') ? {date: '2026-11-15', game: GAME}
                : u.includes('/watch/archive') ? {total: 25, items: [GAME]}
                    : u.includes('/watch/collections') ? {collections: {shortest: [{...GAME, value: 11}], checks: [], capture_streak: [],
                        peaceful: [], promotions: [], pawn_wars: [], stalemates: []}} : {};
        return {ok: true, status: 200, json: async () => body} as Response;
    });
    vi.stubGlobal('fetch', fetchMock);
    return fetchMock;
}

function Probe() {
    const location = useLocation();
    return <pre data-testid="probe">{JSON.stringify(location.state)}</pre>;
}

function renderPage() {
    return render(
        <MemoryRouter initialEntries={['/watch']}>
            <Routes>
                <Route path="/watch" element={<WatchPage/>}/>
                <Route path="/" element={<Probe/>}/>
            </Routes>
        </MemoryRouter>,
    );
}

afterEach(() => vi.unstubAllGlobals());

describe('Watch', () => {
    it('the game of the day and an empty list of running games', async () => {
        stub();
        renderPage();
        expect(await screen.findByTestId('watch-daily')).toHaveAttribute('href', '/game/5');
        expect(await screen.findByTestId('watch-live-empty')).toBeInTheDocument();
    });

    it('games against bots: who plays whom, the move, a live diagram refreshed every BOT_GAMES_POLL_MS (owner, 11.12.2026)', async () => {
        vi.useFakeTimers({shouldAdvanceTime: true});
        let move = 2;
        const fetchMock = stub([], () => [{username: 'kosh', bot_id: 'morphy', player_color: 'black',
            fen: 'rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2', last_move: 'e7e5', move_number: move},
        {username: 'lena', bot_id: 'custom', player_color: 'white',
            fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1', last_move: 'e2e4', move_number: 1}]);
        renderPage();
        const cards = await screen.findAllByTestId('watch-bot-game');
        expect(cards[0]).toHaveTextContent('Paul Charles Morphy — kosh');
        expect(cards[0]).toHaveTextContent('Move 2');
        expect(cards[1]).toHaveTextContent('lena — Workshop opponent');
        expect(screen.getAllByTestId('mini-diagram')).toHaveLength(2);
        // Something is going on: no "nobody plays" although no people play each other.
        expect(screen.queryByTestId('watch-live-empty')).toBeNull();

        move = 3;
        const asks = () => fetchMock.mock.calls.filter(([url]) => String(url).includes('/watch/bot-games')).length;
        const before = asks();
        await act(async () => { await vi.advanceTimersByTimeAsync(BOT_GAMES_POLL_MS); });
        expect(asks()).toBe(before + 1);
        expect((await screen.findAllByTestId('watch-bot-game'))[0]).toHaveTextContent('Move 3');
        vi.useRealTimers();
    });

    it('a failed list of games against bots does not hold back "nobody plays" (review of #849)', async () => {
        stub([], () => { throw new Error('offline'); });
        renderPage();
        expect(await screen.findByTestId('watch-live-empty')).toBeInTheDocument();
    });

    it('"Watch" opens the game in spectator mode on the main board', async () => {
        stub([{game_id: 9, white_username: 'a', white_rating: 1500, black_username: 'b', black_rating: 1490,
            base_time_ms: 180000, increment_ms: 2000, spectators_count: 3}]);
        renderPage();
        fireEvent.click(await screen.findByRole('button', {name: 'Watch'}));
        expect(screen.getByTestId('probe')).toHaveTextContent('{"spectate":9}');
    });

    it('a provisional rating in a live game carries "?" (task 46.6)', async () => {
        stub([{game_id: 9, white_username: 'a', white_rating: 1500, black_username: 'b', black_rating: 1490,
            base_time_ms: 180000, increment_ms: 2000, spectators_count: 3, white_provisional: false, black_provisional: true}]);
        renderPage();
        expect(await screen.findByTestId('watch-live')).toHaveTextContent('a (1500) — b (1490?)');
        // Two columns on a wide window, so more games are seen at once (owner request 19.12).
        expect(screen.getByTestId('watch-live')).toHaveClass('xl:grid-cols-2');
    });

    it('the archive: filters go into the request, paging', async () => {
        const fetchMock = stub();
        renderPage();
        fireEvent.click(screen.getByTestId('watch-tab-archive'));
        expect(await screen.findByTestId('watch-total')).toHaveTextContent('25');
        fireEvent.change(screen.getByTestId('filter-player'), {target: {value: 'tal'}});
        fireEvent.change(screen.getByTestId('filter-year-from'), {target: {value: '1960'}});
        fireEvent.change(screen.getByTestId('filter-eco'), {target: {value: 'B1'}});
        await act(async () => fireEvent.submit(screen.getByTestId('watch-filters')));
        const last = () => String(fetchMock.mock.calls.filter(([u]) => String(u).includes('/watch/archive')).at(-1)![0]);
        expect(last()).toMatch(/player=tal/);
        expect(last()).toMatch(/year_from=1960/);
        expect(last()).toMatch(/eco=B1/);
        await act(async () => fireEvent.click(screen.getByTestId('watch-next')));
        expect(last()).toMatch(/offset=20/);
    });

    it('collections: only non-empty ones are shown', async () => {
        stub();
        renderPage();
        fireEvent.click(screen.getByTestId('watch-tab-collections'));
        expect(await screen.findByTestId('collection-shortest')).toHaveTextContent('11 plies');
        expect(screen.queryByTestId('collection-checks')).toBeNull();
    });
});

describe('Watch: a failed load of the running games (task 48.12)', () => {
    it('says the connection failed instead of "nobody is playing", and "Try again" loads the list', async () => {
        let down = true;
        const fetchMock = stub();
        const ok = fetchMock.getMockImplementation()!;
        fetchMock.mockImplementation(async (url: string) => (down && String(url).includes('/games/live')
            ? {ok: false, status: 503, json: async () => ({})} as Response
            : ok(url)));
        renderPage();
        expect(await screen.findByTestId('watch-live-failed')).toBeInTheDocument();
        expect(screen.queryByTestId('watch-live-empty')).toBeNull();
        down = false;
        await act(async () => fireEvent.click(screen.getByTestId('watch-live-failed-retry')));
        expect(await screen.findByTestId('watch-live-empty')).toBeInTheDocument();
        expect(screen.queryByTestId('watch-live-failed')).toBeNull();
    });

    it('a broken list of running games says so instead of drawing cards from it (task 48.16)', async () => {
        stub([{game_id: 9, white_username: 'anna', white_rating: '1500', black_username: 'bo', black_rating: 1490,
            base_time_ms: 180000, increment_ms: 0, spectators_count: 0}]);
        renderPage();
        expect(await screen.findByTestId('watch-live-failed')).toHaveTextContent('The server sent an unexpected answer');
        expect(screen.queryByTestId('watch-live-empty')).toBeNull();
    });
});

describe('WatchPage: status dots (task 44.1)', () => {
    afterEach(forgetPresence);

    it('the people of the live games carry the status dot, a bot none', async () => {
        stub([{game_id: 9, white_username: 'a', white_rating: 1500, black_username: 'b', black_rating: 1490,
            base_time_ms: 180000, increment_ms: 2000, spectators_count: 0}],
        () => [{username: 'kosh', bot_id: 'morphy', player_color: 'black', fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
            last_move: 'e2e4', move_number: 3}]);
        answerPresence({a: ['playing', 9], b: ['playing', 9], kosh: 'playing'});
        renderPage();
        expect(await screen.findByTestId('watch-bot-game')).toBeInTheDocument();
        await vi.waitFor(() => expect(screen.getAllByTestId('presence-dot')).toHaveLength(3));
        expect(screen.getAllByTestId('presence-dot').map((dot) => dot.getAttribute('data-status'))).toEqual(['playing', 'playing', 'playing']);
        // In the bot game card only the person has one: the dot sits right before "kosh".
        const card = screen.getByTestId('watch-bot-game');
        expect(card.querySelectorAll('[data-testid="presence-dot"]')).toHaveLength(1);
    });
});
