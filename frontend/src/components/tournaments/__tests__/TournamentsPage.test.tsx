// Tournaments (task 15.3): creation, the round-robin table, the bracket, "Play my game", the diploma, refreshing.

import {act, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {MemoryRouter, Route, Routes, useLocation} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {setLanguage} from '../../../i18n';
import {resetBotCatalogCache} from '../../../services/botCatalog';
import {DEFAULT_CONFIG} from '../../../services/personalities';
import {TournamentView, TournamentsPage} from '../TournamentsPage';
import type {Tournament} from '../../../services/tournaments';
import {setToken} from '../../../services/authToken';
import {loadSiteConfig, resetSiteConfig} from '../../../services/beta';
import {clearBotGameSnapshot, saveBotGameSnapshot} from '../../../services/botGameSnapshot';

const players = [
    {seat: 1, kind: 'bot', bot_key: 'morphy', user_id: null, personality_name: null, rating: 2150, place: null, eliminated_round: null, config: null},
    {seat: 2, kind: 'archetype', bot_key: 'archetype:combinator', user_id: null, personality_name: null, rating: 2200, place: null,
        eliminated_round: null, config: {...DEFAULT_CONFIG, target_elo: 2200}},
    {seat: 3, kind: 'bot', bot_key: 'philidor', user_id: null, personality_name: null, rating: 1850, place: null, eliminated_round: null, config: null},
    {seat: 4, kind: 'user', bot_key: null, user_id: 1, personality_name: null, rating: 1200, place: null, eliminated_round: null, config: null},
] as Tournament['players'];

const game = (id: number, round: number, board: number, white: number, black: number, result: string | null = null, extra = {}) => ({
    id, round, board, stage: 'main', white_seat: white, black_seat: black, base_time_ms: 300000, increment_ms: 2000,
    result, game_id: result ? id + 100 : null, ...extra,
});

function roundRobin(overrides: Partial<Tournament> = {}): Tournament {
    return {
        id: 7, format: 'round_robin', size: 4, status: 'active', base_time_ms: 300000, increment_ms: 2000, current_round: 1,
        created_at: '2026-11-13T10:00:00Z', finished_at: null, my_seat: 4, withdrawn: false, players,
        games: [game(1, 1, 1, 1, 4), game(2, 1, 2, 2, 3, '1-0'), game(3, 2, 1, 4, 3), game(4, 2, 2, 1, 2)] as Tournament['games'],
        standings: [
            {seat: 2, points: 1, head_to_head: 0, sonneborn_berger: 0, place: 1},
            {seat: 1, points: 0, head_to_head: 0, sonneborn_berger: 0, place: 2},
            {seat: 4, points: 0, head_to_head: 0, sonneborn_berger: 0, place: 3},
            {seat: 3, points: 0, head_to_head: 0, sonneborn_berger: 0, place: 4},
        ],
        ...overrides,
    };
}

function stub(routes: Record<string, (init?: RequestInit) => unknown>) {
    const fetchMock = vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
        const url = input.toString();
        const key = Object.keys(routes).find((k) => url.endsWith(k));
        return {ok: Boolean(key), status: key ? 200 : 404, json: async () => (key ? routes[key](init) : {})} as Response;
    });
    vi.stubGlobal('fetch', fetchMock);
    return fetchMock;
}

function LocationProbe() {
    const location = useLocation();
    return <pre data-testid="location">{JSON.stringify(location.state)}</pre>;
}

function renderView(path = '/tournaments/7') {
    return render(
        <MemoryRouter initialEntries={[path]}>
            <Routes>
                <Route path="/tournaments/:tournamentId" element={<TournamentView/>}/>
                <Route path="/" element={<LocationProbe/>}/>
            </Routes>
        </MemoryRouter>,
    );
}

beforeEach(() => {
    setLanguage('en', {persist: false});
    resetBotCatalogCache();
    setToken('jwt');
});

afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    localStorage.clear();
    resetSiteConfig();
});

describe('tournament list (layout on shared components, owner plan 18.11)', () => {
    it('arenas and the time machine are cards; my tournaments — a place or a status; an empty list — an empty state', async () => {
        stub({
            '/tournaments': () => [
                {id: 3, format: 'round_robin', size: 6, status: 'finished', my_place: 1},
                {id: 4, format: 'swiss', size: 8, status: 'running', my_place: null},
            ],
            '/bots/catalog': () => ({calibration: null, historical: [], archetypes: []}),
            '/bots/personalities': () => [],
        });
        render(<MemoryRouter><TournamentsPage/></MemoryRouter>);
        expect(screen.getByRole('heading', {level: 1})).toHaveTextContent('Tournaments');
        expect(screen.getByTestId('arenas-link')).toHaveAttribute('href', '/arenas');
        expect(screen.getByTestId('arenas-link')).toHaveTextContent('Arenas');
        expect(screen.getByTestId('time-machine-link')).toHaveAttribute('href', '/time-machine');
        const mine = screen.getByTestId('my-tournaments');
        await waitFor(() => expect(mine.querySelectorAll('a')).toHaveLength(2));
        expect(mine.querySelector('a[href="/tournaments/3"]')).toHaveTextContent('1');
    });

    it('tournaments by players get a card with the wizard only while the server has them switched on (owner, 13.12)', async () => {
        const lists = {
            '/tournaments': () => [],
            '/bots/catalog': () => ({calibration: null, historical: [], archetypes: []}),
            '/bots/personalities': () => [],
        };
        stub({...lists, '/beta/config': () => ({custom_events: false})});
        await loadSiteConfig();
        const off = render(<MemoryRouter><TournamentsPage/></MemoryRouter>);
        expect(screen.queryByTestId('events-link')).toBeNull();
        off.unmount();

        resetSiteConfig();
        stub({...lists, '/beta/config': () => ({custom_events: true})});
        await loadSiteConfig();
        render(<MemoryRouter><TournamentsPage/></MemoryRouter>);
        expect(screen.getByTestId('events-card')).toHaveTextContent('Tournaments by players');
        expect(screen.getByTestId('events-link')).toHaveAttribute('href', '/events');
        expect(screen.getByTestId('events-new-link')).toHaveAttribute('href', '/events/new');
        expect(screen.getByTestId('events-new-link')).toHaveTextContent('Organise a tournament');
    });

    it('without tournaments — an empty state', async () => {
        stub({'/tournaments': () => [], '/bots/catalog': () => ({calibration: null, historical: [], archetypes: []}), '/bots/personalities': () => []});
        render(<MemoryRouter><TournamentsPage/></MemoryRouter>);
        expect(await screen.findByText('No tournaments yet.')).toBeInTheDocument();
    });
});

describe('a signed-out visitor', () => {
    it('does not ask for "my tournaments" or the career, so no refusal shows as an error', async () => {
        setToken(null);
        const fetchMock = stub({
            '/bots/catalog': () => ({calibration: null, historical: [], archetypes: []}),
            '/bots/personalities': () => [],
        });
        render(<MemoryRouter><TournamentsPage/></MemoryRouter>);
        await act(async () => {});
        const asked = fetchMock.mock.calls.map(([input]) => new URL(input.toString(), 'http://x').pathname);
        expect(asked.some((path) => path.endsWith('/tournaments') || path.endsWith('/tournaments/career'))).toBe(false);
        expect(screen.getByTestId('arenas-link')).toBeInTheDocument();
    });

    it('sees one note with sign-in instead of "my tournaments", the career and the creation form (visual pass, step 9)', async () => {
        setToken(null);
        stub({'/bots/catalog': () => ({calibration: null, historical: [], archetypes: []}), '/bots/personalities': () => []});
        render(<MemoryRouter><TournamentsPage/></MemoryRouter>);
        await act(async () => {});
        expect(screen.getByTestId('guest-notice')).toHaveTextContent('Sign in to play a tournament');
        expect(screen.queryByTestId('my-tournaments')).toBeNull();
        expect(screen.queryByTestId('create-tournament')).toBeNull();
        expect(screen.queryByTestId('career')).toBeNull();
        expect(screen.getByTestId('time-machine-link')).toBeInTheDocument();
    });
});

describe('creating a tournament', () => {
    it('choosing opponents by tournament size and sending', async () => {
        const fetchMock = stub({
            '/tournaments': (init) => (init?.method === 'POST' ? {id: 9} : []),
            '/bots/catalog': () => ({calibration: null, historical: [], archetypes: []}),
            '/bots/personalities': () => [],
        });
        render(<MemoryRouter><Routes><Route path="/" element={<TournamentsPage/>}/><Route path="/tournaments/:tournamentId" element={<p>opened</p>}/></Routes></MemoryRouter>);

        expect(await screen.findByText('No tournaments yet.')).toBeInTheDocument();
        expect(screen.getByTestId('opponents-needed')).toHaveTextContent('Choose 3 opponents (0/3)');
        const create = screen.getByRole('button', {name: 'Create tournament'});
        expect(create).toBeDisabled();
        for (const bot of ['Morphy', 'Philidor', 'Staunton', 'Anderssen']) {
            fireEvent.click(screen.getByRole('button', {name: new RegExp(`^${bot}`)}));
        }
        expect(screen.getByTestId('opponents-needed')).toHaveTextContent('(3/3)');  // the fourth was not added
        await act(async () => fireEvent.click(create));

        const post = fetchMock.mock.calls.find(([, init]) => init?.method === 'POST')!;
        const body = JSON.parse(String(post[1]!.body));
        expect(body.format).toBe('round_robin');
        expect(body.participants).toEqual([{kind: 'bot', id: 'morphy'}, {kind: 'bot', id: 'philidor'}, {kind: 'bot', id: 'staunton'}]);
        expect(await screen.findByText('opened')).toBeInTheDocument();
    });

    it('tournament sizes — from the server: a Swiss has only 6 and 8', async () => {
        stub({
            '/tournaments/formats': () => ({round_robin: [4, 6, 8], knockout: [4, 8], swiss: [6, 8]}),
            '/tournaments': () => [],
            '/bots/catalog': () => ({calibration: null, historical: [], archetypes: []}),
            '/bots/personalities': () => [],
        });
        render(<MemoryRouter><TournamentsPage/></MemoryRouter>);
        expect(await screen.findByText('No tournaments yet.')).toBeInTheDocument();
        const [formatSelect, sizeSelect] = screen.getAllByRole('combobox') as HTMLSelectElement[];
        await waitFor(() => expect(Array.from(sizeSelect.options, (o) => o.value)).toEqual(['4', '6', '8']));
        fireEvent.change(formatSelect, {target: {value: 'swiss'}});
        expect(Array.from(sizeSelect.options, (o) => o.value)).toEqual(['6', '8']);
        expect(sizeSelect.value).toBe('6');  // a Swiss has no 4 — the size changed to the first allowed one
        expect(screen.getByTestId('opponents-needed')).toHaveTextContent('(0/5)');
    });

    it('the opponents\' strength — as in the seeding: measured with a mark, without a measurement — the declared one', async () => {
        stub({
            '/tournaments': () => [],
            '/bots/catalog': () => ({
                calibration: {date: '2026-11-14', games: 400},
                historical: [{id: 'morphy', declared_rating: 2150, rating: 2234, measured: true, games: 80, ci95: 90}],
                archetypes: [],
            }),
            '/bots/personalities': () => [],
        });
        render(<MemoryRouter><TournamentsPage/></MemoryRouter>);

        expect(await screen.findByRole('button', {name: /^Morphy/})).toHaveTextContent('2234 (meas.)');
        expect(screen.getByRole('button', {name: /^Philidor/})).not.toHaveTextContent('meas.');
    });
});

describe('tournament', () => {
    it('the round-robin table and starting your own game on the main board', async () => {
        stub({
            '/tournaments/7': () => roundRobin(), '/profile/me': () => ({username: 'Alice'}),
            '/games/1/start?if_started=report': () => ({forfeited: false, game: game(1, 1, 1, 1, 4)}),
        });
        renderView();

        expect(await screen.findByTestId('crosstable')).toBeInTheDocument();
        expect(screen.getByTestId('tournament-status')).toHaveTextContent('Round 1 of 3');
        expect(screen.getByText('Your game decides the round.')).toBeInTheDocument();
        expect(screen.getAllByRole('link', {name: 'Game'})[0]).toHaveAttribute('href', '/game/102');

        await act(async () => fireEvent.click(screen.getByRole('button', {name: 'Play my game'})));
        const state = JSON.parse((await screen.findByTestId('location')).textContent!);
        expect(state.tournamentGame).toMatchObject({
            tournamentId: 7, gameId: 1, color: 'black', baseTimeMs: 300000, incrementMs: 2000, botId: 'morphy', custom: null,
        });
    });

    it('an opponent from the workshop is passed on by character and archetype', async () => {
        const t = roundRobin({games: [game(1, 1, 1, 4, 2), game(2, 1, 2, 1, 3)] as Tournament['games']});
        stub({'/tournaments/7': () => t, '/profile/me': () => ({username: 'Alice'}), '/games/1/start?if_started=report': () => ({forfeited: false})});
        renderView();
        const play = await screen.findByRole('button', {name: 'Play my game'});
        await act(async () => fireEvent.click(play));
        const state = JSON.parse((await screen.findByTestId('location')).textContent!);
        expect(state.tournamentGame.color).toBe('white');
        expect(state.tournamentGame.custom).toMatchObject({archetypeId: 'combinator', config: {target_elo: 2200}});
    });

    it('before the game the player is told that help during it is a loss (task 46.6)', async () => {
        const t = roundRobin({games: [game(1, 1, 1, 4, 2), game(2, 1, 2, 1, 3)] as Tournament['games']});
        stub({'/tournaments/7': () => t, '/profile/me': () => ({username: 'Alice'})});
        renderView();
        await screen.findByRole('button', {name: 'Play my game'});
        expect(screen.getByTestId('tournament-fair-rule').textContent).toMatch(/engine.*coach.*take-backs.*loss/);
    });

    it('under the table the order that decides equal points is named (task 46.6)', async () => {
        stub({'/tournaments/7': () => roundRobin({tiebreaks: ['direct_encounter', 'sonneborn_berger', 'seed', 'unknown', 'constructor', 'toString']}),
            '/profile/me': () => ({username: 'Alice'})});
        renderView();
        expect((await screen.findByTestId('tournament-tiebreaks')).textContent).toBe(
            'Equal points are decided by: the games between them, Sonneborn–Berger (SB), the starting number.');
    });

    it('while the bots play — the page refreshes by itself', async () => {
        vi.useFakeTimers({shouldAdvanceTime: true});
        const running = roundRobin({games: [game(1, 1, 1, 1, 4, '0-1'), game(2, 1, 2, 2, 3)] as Tournament['games']});
        const fetchMock = stub({'/tournaments/7': () => running, '/profile/me': () => ({})});
        renderView();
        expect(await screen.findByText('The other games of the round are being played…')).toBeInTheDocument();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(3500);
        });
        const loads = fetchMock.mock.calls.filter(([url]) => String(url).endsWith('/tournaments/7')).length;
        expect(loads).toBeGreaterThanOrEqual(2);
    });

    it('a knockout bracket with a replay', async () => {
        const knockout = roundRobin({
            format: 'knockout', standings: [],
            games: [
                game(1, 1, 1, 1, 4, '1/2-1/2'), game(5, 1, 1, 4, 1, null, {stage: 'rematch', base_time_ms: 150000, increment_ms: 1000}),
                game(2, 1, 2, 2, 3, '1-0'),
            ] as Tournament['games'],
        });
        stub({'/tournaments/7': () => knockout, '/profile/me': () => ({}), '/games/5/start?if_started=report': () => ({forfeited: false})});
        renderView();
        expect(await screen.findByTestId('bracket')).toBeInTheDocument();
        expect(screen.getAllByText('Semifinal').length).toBeGreaterThan(0);
        expect(screen.getByText('Rematch')).toBeInTheDocument();
        await act(async () => fireEvent.click(screen.getByRole('button', {name: 'Play my game'})));
        const state = JSON.parse((await screen.findByTestId('location')).textContent!);
        expect(state.tournamentGame).toMatchObject({gameId: 5, color: 'white', baseTimeMs: 150000, incrementMs: 1000});
    });

    it('a prizewinner gets a diploma, the winner is named', async () => {
        const finished = roundRobin({
            status: 'finished', finished_at: '2026-11-13T12:00:00Z',
            players: players.map((p) => ({...p, place: p.seat === 4 ? 2 : p.seat === 2 ? 1 : p.seat === 1 ? 3 : 4})),
        });
        stub({'/tournaments/7': () => finished, '/profile/me': () => ({username: 'Alice'})});
        renderView();
        expect(await screen.findByTestId('tournament-winner')).toHaveTextContent('Winner: Combinator');
        const diploma = screen.getByTestId('diploma');
        await waitFor(() => expect(diploma).toHaveTextContent('Alice'));
        expect(diploma).toHaveTextContent('for 2 place');
        expect(screen.getByRole('button', {name: 'Save as PNG'})).toBeInTheDocument();
    });

    it('a broken answer is a message on the page, not a crash of the table (task 48.16)', async () => {
        const broken = {...roundRobin(), standings: [{seat: 2, points: 'one', place: 1}]};
        stub({'/tournaments/7': () => broken, '/profile/me': () => ({username: 'Alice'})});
        renderView();
        expect(await screen.findByRole('alert')).toHaveTextContent('The server sent an unexpected answer');
        expect(screen.queryByTestId('crosstable')).not.toBeInTheDocument();
    });

    it('a load error is shown with the server text', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({
            ok: false, status: 404,
            json: async () => ({detail: {code: 'tournament_not_found', params: {}, message: 'Tournament not found'}}),
        }) as Response));
        renderView();
        expect(await screen.findByRole('alert')).toHaveTextContent('Tournament not found');
    });

    it('an abandoned and restarted game — a loss once the player confirms it, we do not go to the main board', async () => {
        const confirm = vi.fn(() => true);
        vi.stubGlobal('confirm', confirm);
        const fetchMock = stub({
            '/tournaments/7': () => roundRobin(), '/profile/me': () => ({}),
            '/games/1/start?if_started=report': () => ({already_started: true, forfeited: false, game: game(1, 1, 1, 1, 4)}),
            '/games/1/start?if_started=forfeit': () => ({already_started: true, forfeited: true, game: game(1, 1, 1, 1, 4, '1-0')}),
        });
        renderView();
        const button = await screen.findByRole('button', {name: 'Play my game'});
        await act(async () => fireEvent.click(button));
        expect(await screen.findByTestId('tournament-notice')).toHaveTextContent('already started and abandoned');
        expect(confirm).toHaveBeenCalledOnce();
        expect(screen.queryByTestId('location')).toBeNull();
        expect(fetchMock.mock.calls.filter(([url]) => String(url).endsWith('/tournaments/7')).length).toBeGreaterThanOrEqual(2);
    });

    it('a started game is never given up without the player: declining the confirmation changes nothing (41.41)', async () => {
        vi.stubGlobal('confirm', vi.fn(() => false));
        const fetchMock = stub({
            '/tournaments/7': () => roundRobin(), '/profile/me': () => ({}),
            '/games/1/start?if_started=report': () => ({already_started: true, forfeited: false, game: game(1, 1, 1, 1, 4)}),
        });
        renderView();
        const button = await screen.findByRole('button', {name: 'Play my game'});
        await act(async () => fireEvent.click(button));
        expect(fetchMock.mock.calls.some(([url]) => String(url).includes('if_started=forfeit'))).toBe(false);
        expect(screen.queryByTestId('tournament-notice')).toBeNull();
        expect(screen.queryByTestId('location')).toBeNull();
    });

    it('a started game this browser holds is resumed, not lost (41.41)', async () => {
        const confirm = vi.fn(() => true);
        vi.stubGlobal('confirm', confirm);
        saveBotGameSnapshot({
            username: 'Alice', botId: 'alekhine', color: 'black', pgn: '1. e4 *', whiteTimeMs: 60_000, blackTimeMs: 60_000,
            baseMinutes: 10, incrementSeconds: 0, ladder: false, tournamentGameId: 1, tournamentId: 7,
        } as Parameters<typeof saveBotGameSnapshot>[0]);
        const fetchMock = stub({
            '/tournaments/7': () => roundRobin(), '/profile/me': () => ({}),
            '/games/1/start?if_started=report': () => ({already_started: true, forfeited: false, game: game(1, 1, 1, 1, 4)}),
        });
        renderView();
        const button = await screen.findByRole('button', {name: 'Play my game'});
        await act(async () => fireEvent.click(button));
        expect(await screen.findByTestId('location')).toHaveTextContent('null');     // the board, which resumes the snapshot
        expect(confirm).not.toHaveBeenCalled();
        expect(fetchMock.mock.calls.some(([url]) => String(url).includes('if_started=forfeit'))).toBe(false);
        clearBotGameSnapshot();
    });

    it('resigning from a tournament — with a confirmation', async () => {
        vi.stubGlobal('confirm', vi.fn(() => true));
        const fetchMock = stub({
            '/tournaments/7': () => roundRobin(), '/profile/me': () => ({}),
            '/withdraw': () => roundRobin({withdrawn: true}),
        });
        renderView();
        const button = await screen.findByRole('button', {name: 'Withdraw'});
        await act(async () => fireEvent.click(button));
        expect(fetchMock.mock.calls.some(([url, init]) => String(url).endsWith('/tournaments/7/withdraw') && init?.method === 'POST')).toBe(true);
        expect(await screen.findByTestId('tournament-notice')).toHaveTextContent('You withdrew');
    });
});

describe('career (task 15.4)', () => {
    const CAREER = {
        stages: [
            {key: 'main-1', number: 1, invitational: false, hidden: false, unlocked: true, best_place: 2, format: 'round_robin', size: 4,
                base_time_ms: 300000, increment_ms: 0, target: 800, opponents: [{kind: 'archetype', id: 'rusher'}]},
            {key: 'main-2', number: 2, invitational: false, hidden: false, unlocked: false, best_place: null, format: 'knockout', size: 4,
                base_time_ms: 600000, increment_ms: 0, target: 900, opponents: []},
            {key: 'invitational-1', number: 1, invitational: true, hidden: true, unlocked: false, best_place: null},
        ],
    };

    function renderPage() {
        return render(<MemoryRouter><Routes><Route path="/" element={<TournamentsPage/>}/><Route path="/tournaments/:tournamentId" element={<p>opened</p>}/></Routes></MemoryRouter>);
    }

    it('the ladder: passed, closed and hidden stages; starting a stage', async () => {
        const fetchMock = stub({
            '/tournaments': () => [],
            '/tournaments/career': () => CAREER,
            '/tournaments/career/main-1': () => ({id: 12}),
            '/bots/catalog': () => ({calibration: null, historical: [], archetypes: []}),
            '/bots/personalities': () => [],
        });
        renderPage();
        expect(await screen.findByTestId('career-progress')).toHaveTextContent('Tournaments completed: 1 of 3');
        expect(screen.getByTestId('career-main-1')).toHaveTextContent('best place: 2');
        expect(screen.queryByTestId('career-start-main-2')).toBeNull();
        expect(screen.getByTestId('career-invitational-1')).toHaveTextContent('???');
        await act(async () => fireEvent.click(screen.getByTestId('career-start-main-1')));
        expect(fetchMock.mock.calls.some(([url, init]) => String(url).endsWith('/tournaments/career/main-1') && init?.method === 'POST')).toBe(true);
        expect(await screen.findByText('opened')).toBeInTheDocument();
    });

    it('random opponents: nothing to choose, the mode goes to the server', async () => {
        const fetchMock = stub({
            '/tournaments': (init) => (init?.method === 'POST' ? {id: 9} : []),
            '/tournaments/career': () => ({stages: []}),
            '/bots/catalog': () => ({calibration: null, historical: [], archetypes: []}),
            '/bots/personalities': () => [],
        });
        renderPage();
        fireEvent.click(await screen.findByTestId('opponents-mode-stronger'));
        expect(screen.getByTestId('opponents-random')).toHaveTextContent('3 opponents');
        const create = screen.getByRole('button', {name: 'Create tournament'});
        expect(create).toBeEnabled();
        await act(async () => fireEvent.click(create));
        const post = fetchMock.mock.calls.find(([, init]) => init?.method === 'POST')!;
        expect(JSON.parse(String(post[1]!.body))).toMatchObject({random: 'stronger', participants: []});
    });
});

describe('Swiss system (task 15.4)', () => {
    it('a table with Buchholz and rounds "N of 5"', async () => {
        const swiss = roundRobin({
            format: 'swiss', size: 8, current_round: 2,
            standings: [
                {seat: 2, points: 1, head_to_head: 0, sonneborn_berger: 0, place: 1, buchholz: 1.5},
                {seat: 1, points: 0, head_to_head: 0, sonneborn_berger: 0, place: 2, buchholz: 0.5},
                {seat: 4, points: 0, head_to_head: 0, sonneborn_berger: 0, place: 3, buchholz: 0},
                {seat: 3, points: 0, head_to_head: 0, sonneborn_berger: 0, place: 4, buchholz: 0},
            ],
        });
        stub({'/tournaments/7': () => swiss});
        renderView();
        const table = await screen.findByTestId('swiss-table');
        expect(table).toHaveTextContent('Buchholz');
        expect(table).toHaveTextContent('1.5');
        expect(screen.getByTestId('tournament-status')).toHaveTextContent('2');
        expect(screen.getByTestId('tournament-status')).toHaveTextContent('5');
        expect(screen.queryByTestId('crosstable')).toBeNull();
    });
});
