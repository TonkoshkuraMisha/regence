// A player profile: ratings by category, game statistics, a history table with results
// from the profile owner's point of view, navigation and loading errors.

import {fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {MemoryRouter, Route, Routes, useLocation, useParams} from 'react-router-dom';
import {afterEach, beforeAll, describe, expect, it, vi} from 'vitest';
import {cloneElement, type ReactElement} from 'react';
import Profile, {RatingDot, RatingTooltip, toRatingChartPoint} from '../Profile';
import {formatRatingDelta} from '../../services/profile';

// In jsdom the container has zero size and recharts does not draw the chart. We give the chart a fixed
// size — then the points appear in the DOM and can be clicked.
vi.mock('recharts', async (importOriginal) => {
    const actual = await importOriginal<typeof import('recharts')>();
    return {
        ...actual,
        ResponsiveContainer: ({children}: { children: ReactElement }) => (
            <div style={{width: 800, height: 300}}>
                {cloneElement(children as ReactElement<{ width: number; height: number }>, {width: 800, height: 300})}
            </div>
        ),
    };
});

const PROFILE = {
    id: 7,
    username: 'Alice',
    bullet_rating: 1401,
    blitz_rating: 1502,
    rapid_rating: 1603,
    classical_rating: 1704,
    created_at: '2026-03-15T10:00:00Z',
};

const game = (id: number, white: string, black: string, result: string, extra: Record<string, unknown> = {}) => ({
    game_id: id,
    white_username: white,
    white_rating: 1500,
    black_username: black,
    black_rating: 1500,
    status: 'COMPLETED',
    is_rated: true,
    result,
    pgn_date: null,
    site: null,
    eco: null,
    finished_at: '2026-11-01T12:00:00Z',
    ...extra,
});

const GAMES = [
    game(1, 'Alice', 'Bob', '1-0', {eco: 'C20', site: 'Regence', pgn_date: '2026.10.05'}),
    game(2, 'Bob', 'Alice', '1-0'),
    game(3, 'Alice', 'Carol', '1/2-1/2'),
    game(4, 'Dave', 'Alice', '0-1', {pgn_date: '????.??.??'}),
];

type Reply = { ok: boolean; body?: unknown };

const stats = (overrides: Record<string, unknown> = {}) => ({
    total: 0, wins: 0, draws: 0, losses: 0,
    rated_games: {bullet: 0, blitz: 0, rapid: 0, classical: 0},
    ...overrides,
});

const point = (id: number, rating: number, delta: number) => ({
    game_id: id, finished_at: `2026-11-0${id}T12:00:00Z`, rating, delta, color: 'white', result: '1-0',
});

function stubFetch(routes: {
    profile: Reply;
    games?: Reply | ((url: string) => Reply);
    stats?: Reply;
    history?: (url: string) => Reply;
}) {
    const fetchMock = vi.fn(async (input: string | URL | Request) => {
        const url = input.toString();
        let reply: Reply;
        if (url.includes('/games?')) {
            const games = routes.games ?? {ok: true, body: {items: []}};
            reply = typeof games === 'function' ? games(url) : games;
        } else if (url.endsWith('/stats')) {
            reply = routes.stats ?? {ok: false};
        } else if (url.includes('/rating-history')) {
            reply = routes.history ? routes.history(url) : {ok: true, body: {points: []}};
        } else {
            reply = routes.profile;
        }
        return {ok: reply.ok, status: reply.ok ? 200 : 404, json: async () => reply.body} as Response;
    });
    vi.stubGlobal('fetch', fetchMock);
    return fetchMock;
}

function GameStub() {
    const {id} = useParams();
    const location = useLocation();
    return <div>Game {id} ({(location.state as any)?.game?.result})</div>;
}

function renderProfile(path = '/profile/Alice') {
    return render(
        <MemoryRouter initialEntries={[path]}>
            <Routes>
                <Route path="/profile/:targetUsername" element={<Profile/>}/>
                <Route path="/game/:id" element={<GameStub/>}/>
            </Routes>
        </MemoryRouter>,
    );
}

beforeAll(() => {
    // recharts measures the container through ResizeObserver, which jsdom does not have.
    vi.stubGlobal('ResizeObserver', class {
        observe() {
        }

        unobserve() {
        }

        disconnect() {
        }
    });
});

afterEach(() => {
    vi.unstubAllGlobals();
    vi.stubGlobal('ResizeObserver', class {
        observe() {
        }

        unobserve() {
        }

        disconnect() {
        }
    });
});

describe('Profile', () => {
    it('shows four ratings and the registration date', async () => {
        stubFetch({profile: {ok: true, body: PROFILE}});
        renderProfile();

        expect(await screen.findByText('Alice')).toBeInTheDocument();
        for (const rating of ['1401', '1502', '1603', '1704']) {
            expect(screen.getByText(rating)).toBeInTheDocument();
        }
        expect(screen.getByText(/Member since March 15th, 2026/)).toBeInTheDocument();
        expect(screen.getByText('No games yet.')).toBeInTheDocument();
        expect(screen.getByText(/Not enough rated games in this category/)).toBeInTheDocument();
    });

    it('a provisional rating carries "?" with its explanation; a settled one does not (task 46.6)', async () => {
        stubFetch({profile: {ok: true, body: {...PROFILE, provisional: ['bullet']}}});
        renderProfile();
        const bullet = await screen.findByTestId('profile-rating-bullet');
        expect(bullet.textContent).toBe('1401?');
        expect(bullet).toHaveAttribute('title', 'Provisional rating: it settles after the first 30 games.');
        expect(screen.getByTestId('profile-rating-blitz').textContent).toBe('1502');
        expect(screen.getByTestId('profile-rating-blitz')).not.toHaveAttribute('title');
    });

    it('the club ladder is visible when games have been played in it', async () => {
        stubFetch({profile: {ok: true, body: {...PROFILE, ladder: {rating: 1088, games: 4, step: 3, total: 17}}}});
        renderProfile();
        const card = await screen.findByTestId('profile-ladder');
        expect(card).toHaveTextContent('Club ladder');
        expect(card).toHaveTextContent('3/17');
        expect(card).toHaveTextContent('1088');
    });

    it('arena trophies (33.5) — by places; without awards there is no row', async () => {
        stubFetch({profile: {ok: true, body: {...PROFILE, arena_trophies: {gold: 2, silver: 0, bronze: 1}}}});
        const {unmount} = renderProfile();
        const row = await screen.findByTestId('profile-arena-trophies');
        expect(row).toHaveTextContent('Arena trophies');
        expect(screen.getByTestId('profile-trophy-gold')).toHaveTextContent('2');
        expect(screen.getByTestId('profile-trophy-bronze')).toHaveTextContent('1');
        unmount();
        stubFetch({profile: {ok: true, body: {...PROFILE, arena_trophies: {gold: 0, silver: 0, bronze: 0}}}});
        renderProfile();
        await screen.findByText(PROFILE.username);
        expect(screen.queryByTestId('profile-arena-trophies')).toBeNull();
    });

    it('without ladder games there is no card', async () => {
        stubFetch({profile: {ok: true, body: {...PROFILE, ladder: {rating: 1000, games: 0, step: 0, total: 17}}}});
        renderProfile();
        await screen.findByText('Alice');
        expect(screen.queryByTestId('profile-ladder')).toBeNull();
    });

    it('counts wins, draws and losses from the profile owner\'s point of view', async () => {
        stubFetch({
            profile: {ok: true, body: PROFILE},
            games: {ok: true, body: {items: GAMES, total: 4}},
            stats: {ok: true, body: stats({total: 4, wins: 2, draws: 1, losses: 1})},
        });
        renderProfile();

        const rows = await screen.findAllByTitle('Click to view the game');
        expect(rows).toHaveLength(4);
        expect(within(rows[0]).getByText(/Win/)).toBeInTheDocument();     // as White, 1-0
        expect(within(rows[1]).getByText(/Loss/)).toBeInTheDocument();  // as Black, 1-0
        expect(within(rows[2]).getByText(/Draw/)).toBeInTheDocument();
        expect(within(rows[3]).getByText(/Win/)).toBeInTheDocument();     // as Black, 0-1

        // 2 wins out of 4 games.
        expect(screen.getByText('50%')).toBeInTheDocument();
        expect(within(rows[0]).getByText('C20')).toBeInTheDocument();
        expect(within(rows[0]).getByText('2026.10.05')).toBeInTheDocument();
        // An unknown PGN date — the game finish date is taken.
        expect(within(rows[3]).getByText('1 Nov 2026')).toBeInTheDocument();
    });

    it('the opponent\'s name opens their profile', async () => {
        const fetchMock = stubFetch({profile: {ok: true, body: PROFILE}, games: {ok: true, body: {items: GAMES}}});
        renderProfile();

        const rows = await screen.findAllByTitle('Click to view the game');
        fireEvent.click(within(rows[1]).getByText('Bob'));

        await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledWith(expect.stringMatching(/\/api\/v1\/profile\/Bob$/), expect.anything()));
        // A click on the link must not bubble up to the row and open the game viewer.
        expect(screen.queryByText(/^Game 2/)).not.toBeInTheDocument();
    });

    it('a click on a game passes it to the viewer', async () => {
        stubFetch({profile: {ok: true, body: PROFILE}, games: {ok: true, body: {items: GAMES}}});
        renderProfile();

        const rows = await screen.findAllByTitle('Click to view the game');
        fireEvent.click(rows[2]);

        expect(await screen.findByText('Game 3 (1/2-1/2)')).toBeInTheDocument();
    });

    it('an arena no-show is a win or a loss by no-show and opens nothing (task 42.17)', async () => {
        const noShows = [
            game(7, 'Alice', 'Bob', '1-0', {status: 'ABORTED', no_show: true}),
            game(8, 'Carol', 'Alice', '1-0', {status: 'ABORTED', no_show: true}),
        ];
        stubFetch({profile: {ok: true, body: PROFILE}, games: {ok: true, body: {items: [...noShows, GAMES[0]]}}});
        renderProfile();

        const rows = await screen.findAllByTestId('history-no-show');
        expect(rows).toHaveLength(2);
        expect(rows[0]).toHaveTextContent('Win by no-show');
        expect(rows[1]).toHaveTextContent('Loss by no-show');
        expect(screen.getAllByTitle('Click to view the game')).toHaveLength(1);
        expect(screen.getAllByLabelText('Download PGN')).toHaveLength(1);
        fireEvent.click(rows[0]);
        expect(screen.queryByText(/^Game 7/)).toBeNull();
    });

    it('on a phone a long result takes two lines, not the names\' width (visual pass, step 27)', async () => {
        stubFetch({profile: {ok: true, body: PROFILE}, games: {ok: true, body: {items: [
            game(7, 'Alice', 'Bob', '1-0', {status: 'ABORTED', no_show: true})]}}});
        renderProfile();
        const [row] = await screen.findAllByTestId('history-no-show');
        const result = row.querySelector('[data-testid="history-result"]');
        expect(result).toHaveClass('max-w-24', 'sm:max-w-none');
        expect(result).toHaveTextContent('Win by no-show');
    });

    it('the PGN is downloaded by an API link', async () => {
        stubFetch({profile: {ok: true, body: PROFILE}, games: {ok: true, body: {items: GAMES}}});
        renderProfile();

        const links = await screen.findAllByTitle('Download PGN');
        expect(links[0].getAttribute('href')).toMatch(/\/api\/v1\/profile\/games\/1\/pgn$/);
    });

    it('a name with a space is escaped in API requests', async () => {
        const fetchMock = stubFetch({profile: {ok: true, body: {...PROFILE, username: 'Alice B'}}});
        renderProfile('/profile/Alice%20B');

        await screen.findByText('Alice B');
        const urls = fetchMock.mock.calls.map(([url]) => url.toString());
        expect(urls[0]).toMatch(/\/api\/v1\/profile\/Alice%20B$/);
        expect(urls).toContainEqual(expect.stringMatching(/\/profile\/Alice%20B\/games\?limit=30&offset=0$/));
        expect(urls).toContainEqual(expect.stringMatching(/\/profile\/Alice%20B\/stats$/));
        expect(urls.every((url) => !url.includes('Alice B'))).toBe(true);
    });

    it('a non-existent player — an error message', async () => {
        // The server answer for an unknown name (src/api/profile.py): the code user_not_found with the name.
        stubFetch({profile: {ok: false, body: {detail: {code: 'user_not_found', params: {username: 'Alice'}, message: 'User not found'}}}});
        renderProfile();

        expect(await screen.findByText('User Alice not found')).toBeInTheDocument();
    });

    it('a broken profile answer is a message, not a crash (task 48.16)', async () => {
        stubFetch({profile: {ok: true, body: {...PROFILE, blitz_rating: 'unknown'}}});
        renderProfile();

        expect(await screen.findByText(/The server sent an unexpected answer/)).toBeInTheDocument();
    });

    it('a failure to load games does not break the profile', async () => {
        stubFetch({profile: {ok: true, body: PROFILE}, games: {ok: false}});
        renderProfile();

        expect(await screen.findByText('Alice')).toBeInTheDocument();
        expect(screen.getByText('No games yet.')).toBeInTheDocument();
    });
});

describe('Profile: totals and rating history', () => {
    it('totals come from the server for all games, not from the loaded page', async () => {
        stubFetch({
            profile: {ok: true, body: PROFILE},
            games: {ok: true, body: {items: GAMES, total: 120}},
            stats: {ok: true, body: stats({total: 120, wins: 90, draws: 10, losses: 20})},
        });
        renderProfile();

        await screen.findAllByTitle('Click to view the game');
        expect(screen.getByText('120')).toBeInTheDocument();
        expect(screen.getByText('75%')).toBeInTheDocument();
        expect(screen.getByText('90')).toBeInTheDocument();
        expect(screen.getByText('20')).toBeInTheDocument();
    });

    it('the chart of the category with the most games played is shown first', async () => {
        const fetchMock = stubFetch({
            profile: {ok: true, body: PROFILE},
            stats: {ok: true, body: stats({rated_games: {bullet: 3, blitz: 5, rapid: 40, classical: 0}})},
            history: () => ({ok: true, body: {points: [point(1, 1610, 10), point(2, 1603, -7)]}}),
        });
        renderProfile();

        expect(await screen.findByText('Rating trend — rapid')).toBeInTheDocument();
        expect(screen.getByRole('button', {name: 'Rapid'})).toHaveAttribute('aria-pressed', 'true');
        await waitFor(() => {
            const urls = fetchMock.mock.calls.map(([url]) => url.toString());
            expect(urls.some((url) => url.endsWith('/rating-history?category=rapid'))).toBe(true);
        });
        expect(screen.queryByText(/Not enough rated games/)).not.toBeInTheDocument();
    });

    it('switching the category requests its history', async () => {
        const fetchMock = stubFetch({
            profile: {ok: true, body: PROFILE},
            stats: {ok: true, body: stats()},
        });
        renderProfile();
        await screen.findByText('Rating trend — blitz');

        fireEvent.click(screen.getByRole('button', {name: 'Bullet'}));

        expect(await screen.findByText('Rating trend — bullet')).toBeInTheDocument();
        await waitFor(() => {
            const urls = fetchMock.mock.calls.map(([url]) => url.toString());
            expect(urls.some((url) => url.endsWith('/rating-history?category=bullet'))).toBe(true);
        });
    });

    it('the game history is paged', async () => {
        const fetchMock = stubFetch({
            profile: {ok: true, body: PROFILE},
            stats: {ok: true, body: stats({total: 65})},
            games: (url) => ({
                ok: true,
                body: {total: 65, items: [game(url.includes('offset=30') ? 31 : 1, 'Alice', 'Bob', '1-0')]},
            }),
        });
        renderProfile();

        expect(await screen.findByText(/Page 1 of 3 · 65 in total/)).toBeInTheDocument();
        // On a phone the count takes its own line above the buttons (visual pass, step 28).
        expect(screen.getByTestId('games-pager')).toHaveClass('flex-wrap');
        expect(screen.getByTestId('games-pager-count')).toHaveClass('max-sm:order-first', 'max-sm:basis-full');
        expect(screen.getByRole('button', {name: /Newer/})).toBeDisabled();

        fireEvent.click(screen.getByRole('button', {name: /Older/}));

        expect(await screen.findByText(/Page 2 of 3/)).toBeInTheDocument();
        const urls = fetchMock.mock.calls.map(([url]) => url.toString());
        expect(urls.some((url) => url.endsWith('/games?limit=30&offset=30'))).toBe(true);
    });

    it('without totals from the server the page stays working', async () => {
        stubFetch({profile: {ok: true, body: PROFILE}, games: {ok: true, body: {items: GAMES, total: 4}}});
        renderProfile();

        await screen.findAllByTitle('Click to view the game');
        expect(screen.getByText('Rating trend — blitz')).toBeInTheDocument();
        expect(screen.queryByText(/Page \d/)).not.toBeInTheDocument();
    });
});

describe('Profile: the new header next to the old one (task 44.2)', () => {
    // Each category's history: blitz climbed over two games, rapid lost one, bullet and classical have no rated game.
    const trendHistory = (url: string): Reply => {
        if (url.includes('category=blitz')) return {ok: true, body: {points: [point(1, 1490, 10), point(2, 1502, 12)]}};
        if (url.includes('category=rapid')) return {ok: true, body: {points: [point(3, 1603, -7)]}};
        return {ok: true, body: {points: []}};
    };

    it('by default the old header stays and the new one is not drawn', async () => {
        const fetchMock = stubFetch({profile: {ok: true, body: PROFILE}});
        renderProfile();

        expect(await screen.findByTestId('profile-rating-blitz')).toHaveTextContent('1502');
        expect(screen.queryByTestId('profile-hero')).not.toBeInTheDocument();
        // Nor its requests: the cards' short histories go out only with the new header.
        await waitFor(() => expect(fetchMock.mock.calls.some(([input]) => input.toString().includes('/rating-history'))).toBe(true));
        const histories = fetchMock.mock.calls.map(([input]) => input.toString()).filter((url) => url.includes('/rating-history'));
        expect(histories.some((url) => url.includes('limit='))).toBe(false);
    });

    it('?look=new draws the cover, the club title and a card per rating with its change and line', async () => {
        const fetchMock = stubFetch({
            profile: {ok: true, body: {...PROFILE, title: 'candidate', provisional: ['classical']}},
            stats: {ok: true, body: stats({total: 12, wins: 7, draws: 2, losses: 3,
                rated_games: {bullet: 0, blitz: 2, rapid: 1, classical: 0}})},
            history: trendHistory,
        });
        renderProfile('/profile/Alice?look=new');

        const hero = await screen.findByTestId('profile-hero');
        expect(within(hero).getByTestId('profile-cover')).toBeInTheDocument();
        expect(within(hero).getByTestId('profile-title')).toHaveTextContent('Candidate master');
        expect(within(hero).getByText(/Member since March 15th, 2026/)).toBeInTheDocument();
        // The old header is not there: one header at a time.
        expect(screen.queryByTestId('profile-rating-blitz')).not.toBeInTheDocument();

        const totals = within(hero).getByTestId('profile-totals');
        expect(totals).toHaveTextContent('12 games');
        expect(totals).toHaveTextContent('58% wins');
        expect(totals).toHaveTextContent('7 / 2 / 3');

        const blitz = within(hero).getByTestId('rating-card-blitz');
        expect(blitz).toHaveTextContent('1502');
        expect(blitz).toHaveTextContent('2 rated games');
        expect(await within(blitz).findByTestId('rating-change-blitz')).toHaveTextContent('+22');
        expect(within(blitz).getByTestId('rating-change-blitz')).toHaveAttribute('title', 'Change over the last 2 games');
        expect(within(blitz).getByTestId('rating-line-blitz')).toBeInTheDocument();
        expect(await within(hero).findByTestId('rating-change-rapid')).toHaveTextContent('-7');
        // No rated game - no change, no line, a word instead; a provisional rating keeps its "?".
        const classical = within(hero).getByTestId('rating-card-classical');
        expect(await within(classical).findByText('No rated games yet')).toBeInTheDocument();
        expect(within(classical).queryByTestId('rating-line-classical')).not.toBeInTheDocument();
        expect(classical).toHaveTextContent('1704?');

        // The cards ask only for the latest games of each category, not the whole history.
        const asked = fetchMock.mock.calls.map(([input]) => input.toString()).filter((url) => url.includes('/rating-history'));
        for (const category of ['bullet', 'blitz', 'rapid', 'classical']) {
            expect(asked.some((url) => url.endsWith(`/profile/Alice/rating-history?category=${category}&limit=20`))).toBe(true);
        }
    });

    it('arena trophies stand in the line of totals of the new header', async () => {
        stubFetch({profile: {ok: true, body: {...PROFILE, arena_trophies: {gold: 2, silver: 0, bronze: 1}}}});
        renderProfile('/profile/Alice?look=new');

        const trophies = await screen.findByTestId('profile-hero-trophies');
        expect(trophies).toHaveTextContent('2');
        expect(screen.queryByTestId('profile-arena-trophies')).not.toBeInTheDocument();
    });
});

describe('Profile: rating chart', () => {
    it('a chart point holds the game, the date and time and the rating change', () => {
        const point = toRatingChartPoint({
            game_id: 12, finished_at: '2026-11-01T12:30:00Z', rating: 1512, delta: 12,
        });

        expect(point).toMatchObject({seq: 0, game_id: 12, rating: 1512, delta: 12, date: '1 Nov'});
        expect(point.dayKey).toMatch(/^2026-11-0[12]$/);
        expect(point.fullDate).toMatch(/^November 1st, 2026, \d{2}:\d{2}$/);
    });

    it.each([[12, '+12'], [-10, '-10'], [0, '0']])('a change of %d is shown as %s', (delta, text) => {
        expect(formatRatingDelta(delta)).toBe(text);
    });

    it('the tooltip shows the date, the rating and the change per game', () => {
        const point = {seq: 0, game_id: 3, rating: 1490, delta: -10, dayKey: '2026-11-02', date: '2 Nov', time: '18:05',
            fullDate: '2 November 2026, 18:05'};
        render(<RatingTooltip active payload={[{payload: point}]}/>);

        expect(screen.getByText('2 November 2026, 18:05')).toBeInTheDocument();
        expect(screen.getByText(/1490/).textContent).toBe('1490 (-10)');
    });

    it('without an active point there is no tooltip', () => {
        const {container} = render(<RatingTooltip active={false} payload={[]}/>);
        expect(container).toBeEmptyDOMElement();
    });

    it('a click on a point reports the game id', () => {
        const onSelect = vi.fn();
        const point = {seq: 0, game_id: 42, rating: 1500, delta: 8, dayKey: '2026-11-01', date: '1 Nov', time: '12:00',
            fullDate: '1 November 2026, 12:00'};
        render(<svg><RatingDot cx={10} cy={20} payload={point} onSelect={onSelect}/></svg>);

        fireEvent.click(screen.getByRole('link', {name: /rating 1500/}));
        expect(onSelect).toHaveBeenCalledWith(42);
    });

    it('a forfeit point (no game) says so and opens its tournament (cold audit 16.12.2026, item 5)', () => {
        const point = toRatingChartPoint({game_id: null, finished_at: '2026-11-01T12:30:00Z', rating: 1488, delta: -12,
            kind: 'forfeit', tournament_id: 7});
        expect(point).toMatchObject({game_id: null, tournament_id: 7});
        render(<RatingTooltip active payload={[{payload: point}]}/>);
        expect(screen.getByTestId('chart-forfeit').textContent).toBe('A loss by forfeit in a tournament with bots');
        expect(screen.getByText('Click to open the tournament')).toBeInTheDocument();
        const onSelect = vi.fn();
        const onSelectTournament = vi.fn();
        render(<svg><RatingDot cx={10} cy={20} payload={point} onSelect={onSelect} onSelectTournament={onSelectTournament}/></svg>);
        fireEvent.click(screen.getByRole('link', {name: /Tournament forfeit .*rating 1488/}));
        expect(onSelectTournament).toHaveBeenCalledWith(7);
        expect(onSelect).not.toHaveBeenCalled();
    });

    it('a click on a point on the profile page opens the review of that game', async () => {
        stubFetch({
            profile: {ok: true, body: PROFILE},
            stats: {ok: true, body: stats({rated_games: {bullet: 0, blitz: 2, rapid: 0, classical: 0}})},
            history: () => ({ok: true, body: {points: [point(1, 1510, 10), point(2, 1502, -8)]}}),
        });
        renderProfile();

        const dots = await screen.findAllByRole('link', {name: /^Game of /});
        expect(dots).toHaveLength(2);
        expect(dots[1]).toHaveAccessibleName(/rating 1502/);

        fireEvent.click(dots[1]);

        expect(await screen.findByText(/^Game 2/)).toBeInTheDocument();
    });
});

