// The arena page beside the table (task 48.34), through the page's real requests: the leaders' games as small live boards
// under the chat - read again every BOARDS_POLL_MS, the clock of the side to move running between two reads, a click
// opening the game on the main board - and a click on a name in the table opening that player's games with their
// opponents. Time is a test input (fake timers).
import {act, fireEvent, render, screen, within} from '@testing-library/react';
import {MemoryRouter, Route, Routes, useLocation} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {setToken} from '../../../services/authToken';
import {ArenaPage} from '../ArenaPages';
import {BOARDS_FAILURES_TO_HIDE, BOARDS_POLL_MS} from '../ArenaTopBoards';

const SOON = new Date(Date.now() + 40 * 60_000).toISOString();
const ARENA = {id: 3, schedule_key: 'blitz-3+2', base_time_ms: 180000, increment_ms: 2000, starts_at: new Date().toISOString(),
    ends_at: SOON, status: 'running', me: null, standings: [
        {place: 1, username: 'leader', rating: 1700, score: 9, games: 4, sheet: [2, 2, 4, 1]},
        {place: 2, username: null, hidden: true, rating: null, score: 4, games: 2, sheet: [2, 2]},
    ]};
const side = (username: string, time_ms: number, score = 0) => ({username, bot: false, score, time_ms});
const BOARD = {game_id: 77, fen: 'rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1', last_move: 'e2e4',
    turn: 'black', state_version: 1, white: side('leader', 170_000, 9), black: side('rival', 175_000, 2)};
const GAMES = {username: 'leader', games: [
    {game_id: 501, color: 'white', outcome: 'win', points: 2, berserk: false,
        opponent: {username: 'rival', rating: 1600, bot: false}},
    {game_id: 502, color: 'black', outcome: 'draw', points: 1, berserk: true,
        opponent: {username: null, rating: null, bot: false, hidden: true}},
    {game_id: 503, color: 'white', outcome: null, points: null, berserk: false,
        opponent: {username: 'KingBot_C', rating: 2000, bot: true}},
]};

function Probe() {
    const location = useLocation();
    return <pre data-testid="probe">{`${location.pathname} ${JSON.stringify(location.state)}`}</pre>;
}

function open() {
    return render(
        <MemoryRouter initialEntries={['/arenas/3']}>
            <Routes>
                <Route path="/arenas/:arenaId" element={<ArenaPage/>}/>
                <Route path="/" element={<Probe/>}/>
            </Routes>
        </MemoryRouter>,
    );
}

/** A server answering the arena page, its chat, the boards (whatever `boards` holds now) and the player's games. */
function serve(boards: { current: object[] }, arena: object = ARENA) {
    const calls: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        calls.push(url);
        const body = url.includes('/boards') ? {boards: boards.current}
            : url.includes('/players/') ? GAMES
                : url.includes('/chat') ? {lines: [], can_write: false, kid_mode: false}
                    : arena;
        return {ok: true, status: 200, json: async () => body} as Response;
    }));
    return calls;
}

beforeEach(() => {
    setToken('jwt');
    vi.useFakeTimers({shouldAdvanceTime: true});
    // A visible page: the boards poll and their clock tick only while it is (hooks/useTick.ts); jsdom reports hidden.
    Object.defineProperty(document, 'hidden', {configurable: true, get: () => false});
});
afterEach(() => {
    setToken(null);
    vi.useRealTimers();
    vi.unstubAllGlobals();
    delete (document as {hidden?: boolean}).hidden;
});

describe('the top boards beside the table (task 48.34)', () => {
    it('shows the leaders\' games under the chat, runs the clock of the side to move and reads them again', async () => {
        const boards = {current: [BOARD]};
        const calls = serve(boards);
        open();
        const board = await screen.findByTestId('arena-top-board');
        const section = screen.getByTestId('arena-top-boards');
        expect(screen.getByTestId('arena-chat').compareDocumentPosition(section) & Node.DOCUMENT_POSITION_FOLLOWING)
            .toBeTruthy();
        expect(board).toHaveAccessibleName('Watch leader against rival');
        const [blackClock, whiteClock] = within(board).getAllByTestId('arena-top-board-clock');
        expect(blackClock).toHaveTextContent('02:55');
        expect(whiteClock).toHaveTextContent('02:50');

        await act(async () => {
            await vi.advanceTimersByTimeAsync(2_100);       // black thinks: only their clock runs between two reads
        });
        expect(within(board).getAllByTestId('arena-top-board-clock')[0]).toHaveTextContent(/02:5[23]/);
        expect(within(board).getAllByTestId('arena-top-board-clock')[1]).toHaveTextContent('02:50');

        const reads = calls.filter((url) => url.endsWith('/arenas/3/boards')).length;
        boards.current = [{...BOARD, game_id: 78, white: side('second', 60_000), black: side('third', 61_000)}];
        await act(async () => {
            await vi.advanceTimersByTimeAsync(BOARDS_POLL_MS);
        });
        expect(calls.filter((url) => url.endsWith('/arenas/3/boards')).length).toBeGreaterThan(reads);
        expect(await screen.findByRole('button', {name: 'Watch second against third'})).toBeInTheDocument();
    });

    it('an older answer landing after a newer one is not shown (review of 48.34)', async () => {
        const pending: Array<(boards: object[]) => void> = [];
        vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
            const url = String(input);
            const body = url.includes('/boards')
                ? await new Promise<object[]>((resolve) => pending.push(resolve)).then((boards) => ({boards}))
                : url.includes('/chat') ? {lines: [], can_write: false, kid_mode: false} : ARENA;
            return {ok: true, status: 200, json: async () => body} as Response;
        }));
        open();
        await screen.findByTestId('arena-chat');
        await act(async () => {
            await vi.advanceTimersByTimeAsync(BOARDS_POLL_MS);
        });
        expect(pending.length).toBeGreaterThanOrEqual(2);
        await act(async () => {
            pending[pending.length - 1]([{...BOARD, game_id: 78, white: side('second', 60_000), black: side('third', 61_000)}]);
            await vi.advanceTimersByTimeAsync(10);
            pending[0]([BOARD]);                            // the slow first read comes last
            await vi.advanceTimersByTimeAsync(10);
        });
        expect(screen.getByRole('button', {name: 'Watch second against third'})).toBeInTheDocument();
        expect(screen.queryByRole('button', {name: 'Watch leader against rival'})).toBeNull();
    });

    it('every answer slower than the poll still shows, the newest so far (cold audit 27.12, task 39.200)', async () => {
        const pending: Array<(boards: object[]) => void> = [];
        vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
            const url = String(input);
            const body = url.includes('/boards')
                ? await new Promise<object[]>((resolve) => pending.push(resolve)).then((boards) => ({boards}))
                : url.includes('/chat') ? {lines: [], can_write: false, kid_mode: false} : ARENA;
            return {ok: true, status: 200, json: async () => body} as Response;
        }));
        open();
        await screen.findByTestId('arena-chat');
        await act(async () => {
            await vi.advanceTimersByTimeAsync(BOARDS_POLL_MS * 2);   // three reads asked, none answered yet
        });
        expect(pending.length).toBeGreaterThanOrEqual(3);
        await act(async () => {
            pending[0]([BOARD]);                            // each answer lands after the next read was asked
            await vi.advanceTimersByTimeAsync(10);
        });
        expect(screen.getByRole('button', {name: 'Watch leader against rival'})).toBeInTheDocument();
        await act(async () => {
            pending[1]([{...BOARD, game_id: 78, white: side('second', 60_000), black: side('third', 61_000)}]);
            await vi.advanceTimersByTimeAsync(10);
        });
        expect(screen.getByRole('button', {name: 'Watch second against third'})).toBeInTheDocument();
    });

    it('failed reads in a row hide the boards instead of leaving their clocks to run down (review of 48.34)', async () => {
        let failing = false;
        vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
            const url = String(input);
            if (url.includes('/boards') && failing) return {ok: false, status: 400, json: async () => ({detail: 'x'})} as Response;
            const body = url.includes('/boards') ? {boards: [BOARD]}
                : url.includes('/chat') ? {lines: [], can_write: false, kid_mode: false} : ARENA;
            return {ok: true, status: 200, json: async () => body} as Response;
        }));
        open();
        await screen.findByTestId('arena-top-board');
        failing = true;
        await act(async () => {
            await vi.advanceTimersByTimeAsync(BOARDS_POLL_MS * (BOARDS_FAILURES_TO_HIDE - 1));
        });
        expect(screen.getByTestId('arena-top-board')).toBeInTheDocument();      // one bad read more is still allowed
        await act(async () => {
            await vi.advanceTimersByTimeAsync(BOARDS_POLL_MS);
        });
        expect(screen.queryByTestId('arena-top-boards')).toBeNull();
    });

    it('a click opens the game on the main board as a spectator', async () => {
        serve({current: [BOARD]});
        open();
        fireEvent.click(await screen.findByTestId('arena-top-board'));
        expect(screen.getByTestId('probe')).toHaveTextContent('/ {"spectate":77}');
    });

    it('no game in progress, or an arena not running: nothing is shown and nothing is read', async () => {
        serve({current: []});
        const view = open();
        await screen.findByTestId('arena-chat');
        expect(screen.queryByTestId('arena-top-boards')).toBeNull();
        view.unmount();

        const calls = serve({current: [BOARD]}, {...ARENA, status: 'finished'});
        open();
        await screen.findByTestId('arena-rules');
        expect(screen.queryByTestId('arena-top-boards')).toBeNull();
        expect(calls.some((url) => url.includes('/boards'))).toBe(false);
    });
});

describe('a click on a name opens the player\'s games (task 48.34)', () => {
    it('lists the games with the opponents, colours, results and points; a hidden child is no button', async () => {
        const calls = serve({current: []});
        open();
        const names = await screen.findAllByTestId('arena-player-open');
        expect(names.map((name) => name.textContent)).toEqual(['leader']);     // the hidden child has no name to open
        fireEvent.click(names[0]);
        const card = await screen.findByTestId('arena-player-card');
        expect(card).toHaveAccessibleName('leader in this tournament');
        const rows = await within(card).findAllByTestId('arena-player-game');
        expect(rows.map((row) => row.textContent)).toEqual([
            '1rival 1600○12', '2Hidden player●½1 ⚔', '3KingBot_C 🤖 2000○playing–']);
        expect(within(rows[0]).getByRole('link', {name: '1'})).toHaveAttribute('href', '/game/501');
        expect(calls.some((url) => url.endsWith('/arenas/3/players/leader'))).toBe(true);

        fireEvent.click(screen.getByTestId('arena-player-card-close'));
        expect(screen.queryByTestId('arena-player-card')).toBeNull();
    });
});
