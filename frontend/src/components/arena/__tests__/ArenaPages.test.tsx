// Arenas (task 17.2): the list, joining, a pair search with a retry and a move to the board, a table with "fire", the lobby announcement.

import {act, fireEvent, render, screen, within} from '@testing-library/react';
import {MemoryRouter, Route, Routes, useLocation} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {setToken} from '../../../services/authToken';
import {clock, controlLabel, secondsUntil} from '../../../services/arenas';
import {resetPresence} from '../../../services/presence';
import {ArenaPage, ArenasPage, REFRESH_MS, SEARCH_PATIENCE_TICKS, WAIT_POLL_MS} from '../ArenaPages';
import {ArenaBanner} from '../ArenaNow';
import {notificationText} from '../../social/SocialHeader';
import {notificationLink} from '../../../services/social';
import type {AppNotification} from '../../../services/social';
import {makeI18n} from '../../../i18n';
import {soundEngine} from '../../../services/soundEngine';

const SOON = new Date(Date.now() + 40 * 60_000).toISOString();
const RUNNING = {id: 3, schedule_key: 'blitz-3+2', base_time_ms: 180000, increment_ms: 2000, starts_at: new Date().toISOString(),
    ends_at: SOON, status: 'running'};

function Probe() {
    const location = useLocation();
    return <pre data-testid="probe">{location.pathname}</pre>;
}

function routes(path: string) {
    return render(
        <MemoryRouter initialEntries={[path]}>
            <Routes>
                <Route path="/arenas" element={<ArenasPage/>}/>
                <Route path="/arenas/:arenaId" element={<ArenaPage/>}/>
                <Route path="/" element={<Probe/>}/>
            </Routes>
        </MemoryRouter>,
    );
}

beforeEach(() => {
    setToken('jwt');
    vi.useFakeTimers({shouldAdvanceTime: true});
});
afterEach(() => {
    setToken(null);
    vi.useRealTimers();
    vi.unstubAllGlobals();
});

describe('arenas', () => {
    it('time and control', () => {
        expect(controlLabel({base_time_ms: 180000, increment_ms: 2000})).toBe('3+2');
        expect(clock(125)).toBe('2:05');
        expect(clock(3725)).toBe('1:02:05');
        expect(secondsUntil(new Date(1000).toISOString(), 5000)).toBe(0);
    });

    it('the arena list', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => ({arenas: [{...RUNNING, players: 12}]})} as Response)));
        routes('/arenas');
        expect(await screen.findByTestId('arena-3')).toHaveTextContent('Arena 3+2');
        expect(screen.getByTestId('arena-3-players')).toHaveTextContent('players: 12');
    });

    it('joining starts the search by itself: a retry and a move to the board when the game is created', async () => {
        let joined = false;
        let readyCalls = 0;
        const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
            const u = String(url);
            let body: unknown;
            if (u.endsWith('/join')) {
                joined = true;
                body = {joined: true};
            } else if (u.endsWith('/ready')) {
                readyCalls += 1;
                body = readyCalls < 2 ? {waiting: true} : {game_id: 77};
            } else {
                body = {...RUNNING, standings: [{place: 1, username: 'magnus', score: 6, games: 3, wins: 3, fire: true, rating: 2800}],
                    me: {joined, waiting: false, current_game_id: null}};
            }
            return {ok: true, status: 200, json: async () => body, method: init?.method} as unknown as Response;
        });
        vi.stubGlobal('fetch', fetchMock);
        routes('/arenas/3');
        expect(await screen.findByTestId('arena-standings')).toHaveTextContent('magnus');
        expect(screen.getByLabelText('On fire: points are doubled')).toBeInTheDocument();
        await act(async () => fireEvent.click(screen.getByTestId('arena-join')));
        // Owner report 28.12.2026: no second press of "Play" - joining is asking to play.
        expect(await screen.findByTestId('arena-searching')).toBeInTheDocument();
        expect(screen.queryByTestId('arena-play')).toBeNull();
        await act(async () => {
            vi.advanceTimersByTime(WAIT_POLL_MS + 100);
        });
        expect(await screen.findByTestId('probe')).toHaveTextContent('/');
        expect(readyCalls).toBeGreaterThanOrEqual(2);
    });

    it('joining a full arena seats the player in a split, and the search starts there without "Play" (review of 48.43)', async () => {
        let joined = false;
        const readyIds: string[] = [];
        vi.stubGlobal('fetch', vi.fn(async (url: string) => {
            const u = String(url);
            let body: unknown;
            if (u.endsWith('/join')) {
                joined = true;
                body = {joined: true, arena_id: 4};
            } else if (u.endsWith('/ready')) {
                readyIds.push(u);
                body = {waiting: true};
            } else {
                const split = /\/4(\?|$)/.test(u);
                body = {...RUNNING, id: split ? 4 : 3, standings: [],
                    me: {joined: split && joined, waiting: false, current_game_id: null}};
            }
            return {ok: true, status: 200, json: async () => body} as unknown as Response;
        }));
        routes('/arenas/3');
        const joinButton = await screen.findByTestId('arena-join');
        await act(async () => fireEvent.click(joinButton));
        expect(await screen.findByTestId('arena-searching')).toBeInTheDocument();
        expect(readyIds.length).toBeGreaterThanOrEqual(1);
        expect(readyIds.every((u) => u.includes('/4/ready'))).toBe(true);
    });

    it('joining a scheduled arena searches from its start, and opening a joined arena does not search by itself', async () => {
        let status = 'scheduled';
        let joined = false;
        let readyCalls = 0;
        vi.stubGlobal('fetch', vi.fn(async (url: string) => {
            const u = String(url);
            let body: unknown;
            if (u.endsWith('/join')) {
                joined = true;
                body = {joined: true};
            } else if (u.endsWith('/ready')) {
                readyCalls += 1;
                body = {waiting: true};
            } else {
                body = {...RUNNING, status, standings: [], me: {joined, waiting: false, current_game_id: null}};
            }
            return {ok: true, status: 200, json: async () => body} as unknown as Response;
        }));
        const first = routes('/arenas/3');
        const joinButton = await screen.findByTestId('arena-join');
        await act(async () => fireEvent.click(joinButton));
        expect(readyCalls).toBe(0);                     // not started yet: nothing to look for
        status = 'running';
        await act(async () => {
            vi.advanceTimersByTime(REFRESH_MS + 100);   // the page's next look sees it running
        });
        expect(await screen.findByTestId('arena-searching')).toBeInTheDocument();
        expect(readyCalls).toBeGreaterThanOrEqual(1);
        first.unmount();

        readyCalls = 0;
        routes('/arenas/3');                            // a later visit, already joined: "Play" waits for the player
        expect(await screen.findByTestId('arena-play')).toBeInTheDocument();
        expect(readyCalls).toBe(0);
    });

    it('a "too many requests" answer pauses the search instead of ending it (task 43.12)', async () => {
        let readyCalls = 0;
        const fetchMock = vi.fn(async (url: string) => {
            const u = String(url);
            if (u.endsWith('/ready')) {
                readyCalls += 1;
                if (readyCalls === 1) {
                    return {ok: false, status: 429, headers: new Headers({'Retry-After': '1'}),
                        json: async () => ({detail: {code: 'rate_limited', params: {}}})} as unknown as Response;
                }
                return {ok: true, status: 200, json: async () => ({game_id: 77})} as unknown as Response;
            }
            const body = {...RUNNING, standings: [], me: {joined: true, waiting: false, current_game_id: null}};
            return {ok: true, status: 200, json: async () => body} as unknown as Response;
        });
        vi.stubGlobal('fetch', fetchMock);
        routes('/arenas/3');
        fireEvent.click(await screen.findByTestId('arena-play'));
        expect(await screen.findByTestId('arena-searching')).toBeInTheDocument();
        await act(async () => {
            vi.advanceTimersByTime(WAIT_POLL_MS + 100);
        });
        expect(await screen.findByTestId('probe')).toHaveTextContent('/');
        expect(readyCalls).toBeGreaterThanOrEqual(2);
    });

    it('a server update\'s seconds without an answer pause the search instead of ending it (22.12.2026)', async () => {
        // The update restarts nginx: one "Play" finds no connection, the next a gateway error without the server's code,
        // and the one after that is paired - the player never had to press "Play" again.
        let readyCalls = 0;
        const fetchMock = vi.fn(async (url: string) => {
            const u = String(url);
            if (u.endsWith('/ready')) {
                readyCalls += 1;
                if (readyCalls === 1) throw new TypeError('Failed to fetch');
                if (readyCalls === 2) {
                    return {ok: false, status: 502, json: async () => { throw new SyntaxError('not JSON'); }} as unknown as Response;
                }
                return {ok: true, status: 200, json: async () => ({game_id: 77})} as unknown as Response;
            }
            const body = {...RUNNING, standings: [], me: {joined: true, waiting: false, current_game_id: null}};
            return {ok: true, status: 200, json: async () => body} as unknown as Response;
        });
        vi.stubGlobal('fetch', fetchMock);
        routes('/arenas/3');
        fireEvent.click(await screen.findByTestId('arena-play'));
        expect(await screen.findByTestId('arena-searching')).toBeInTheDocument();
        await act(async () => {
            vi.advanceTimersByTime(WAIT_POLL_MS + 100);
        });
        expect(screen.queryByRole('alert')).toBeNull();
        expect(screen.getByTestId('arena-searching')).toBeInTheDocument();
        await act(async () => {
            vi.advanceTimersByTime(WAIT_POLL_MS);
        });
        expect(await screen.findByTestId('probe')).toHaveTextContent('/');
        expect(readyCalls).toBe(3);
    });

    it('a server that stays away ends the search with the error after SEARCH_PATIENCE_TICKS failed asks in a row', async () => {
        // One answer in between starts the count again: SEARCH_PATIENCE_TICKS failures, a "waiting", then as many again.
        let readyCalls = 0;
        const fetchMock = vi.fn(async (url: string) => {
            const u = String(url);
            if (u.endsWith('/ready')) {
                readyCalls += 1;
                if (readyCalls === SEARCH_PATIENCE_TICKS + 1) {
                    return {ok: true, status: 200, json: async () => ({waiting: true})} as unknown as Response;
                }
                throw new TypeError('Failed to fetch');
            }
            const body = {...RUNNING, standings: [], me: {joined: true, waiting: false, current_game_id: null}};
            return {ok: true, status: 200, json: async () => body} as unknown as Response;
        });
        vi.stubGlobal('fetch', fetchMock);
        routes('/arenas/3');
        fireEvent.click(await screen.findByTestId('arena-play'));
        expect(await screen.findByTestId('arena-searching')).toBeInTheDocument();
        // One tick at a time, each answer in before the next ask - as two seconds apart they are.
        for (let tick = 0; tick < 2 * SEARCH_PATIENCE_TICKS; tick += 1) {
            await act(async () => {
                vi.advanceTimersByTime(WAIT_POLL_MS);
            });
        }
        expect(readyCalls).toBe(2 * SEARCH_PATIENCE_TICKS + 1);
        expect(screen.getByTestId('arena-searching')).toBeInTheDocument();
        await act(async () => {
            vi.advanceTimersByTime(WAIT_POLL_MS);
        });
        expect(await screen.findByRole('alert')).toHaveTextContent('No connection to the server');
        expect(screen.queryByTestId('arena-searching')).toBeNull();
        const asked = readyCalls;
        await act(async () => {
            vi.advanceTimersByTime(3 * WAIT_POLL_MS);
        });
        expect(readyCalls).toBe(asked);
    });

    it('a closed page leaves the waiting line at once, with a request that outlives the page (task 41.38)', async () => {
        const fetchMock = vi.fn(async (url: string) => {
            const u = String(url);
            const body = u.endsWith('/ready') ? {waiting: true} : u.endsWith('/leave-waiting') ? {waiting: false}
                : {...RUNNING, standings: [], me: {joined: true, waiting: false, current_game_id: null}};
            return {ok: true, status: 200, json: async () => body} as unknown as Response;
        });
        vi.stubGlobal('fetch', fetchMock);
        routes('/arenas/3');
        fireEvent.click(await screen.findByTestId('arena-play'));
        expect(await screen.findByTestId('arena-searching')).toBeInTheDocument();
        await act(async () => {
            window.dispatchEvent(new Event('pagehide'));
        });
        const leaves = (fetchMock.mock.calls as unknown as [string, RequestInit][]).filter(([u]) => u.endsWith('/leave-waiting'));
        expect(leaves.length).toBeGreaterThanOrEqual(1);
        expect(leaves[0][1].keepalive).toBe(true);
    });

    it('a broken arena answer is a message on the page, not a crash of the table (task 48.16)', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => ({
            ...RUNNING, standings: [{place: 1, username: 'magnus', score: 'six'}], me: null,
        })} as Response)));
        routes('/arenas/3');
        expect(await screen.findByText(/The server sent an unexpected answer/)).toBeInTheDocument();
        expect(screen.queryByText('magnus')).not.toBeInTheDocument();
    });

    it('the lobby announcement', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => ({arena: RUNNING})} as Response)));
        render(<MemoryRouter><ArenaBanner/></MemoryRouter>);
        expect(await screen.findByTestId('arena-banner')).toHaveAttribute('href', '/arenas/3');
    });
});

describe('Swiss between people', () => {
    it('a name with rounds, "round N of M", no "Play" button — the game opens by itself', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => ({
            ...RUNNING, format: 'swiss', rounds: 5, current_round: 2, standings: [],
            me: {joined: true, waiting: false, current_game_id: null},
        })} as Response)));
        routes('/arenas/3');
        expect(await screen.findByText('Swiss 3+2, 5 rounds')).toBeInTheDocument();
        expect(screen.getByTestId('arena-timing')).toHaveTextContent('round 2 of 5');
        expect(screen.queryByTestId('arena-play')).toBeNull();
        expect(screen.getByTestId('swiss-waiting')).toBeInTheDocument();
    });
});

describe('fair end of the arena (33.1)', () => {
    it('before the last start — a countdown; after — finishing and no "Play" button; performance in the table', async () => {
        const lastStart = new Date(Date.now() + 10 * 60_000).toISOString();
        const standings = [{place: 1, username: 'misha', score: 4, games: 2, wins: 2, fire: true, rating: 1500, performance: 1900}];
        let current: Record<string, unknown> = {...RUNNING, last_start_at: lastStart, open_games: 0, standings,
            me: {joined: true, waiting: false, current_game_id: null}};
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => current} as Response)));
        const view = routes('/arenas/3');
        expect(await screen.findByTestId('arena-timing')).toHaveTextContent('last start in 10:0');
        expect(screen.getByTestId('arena-play')).toBeInTheDocument();
        expect(screen.getByTestId('arena-perf-misha')).toHaveTextContent('1900');
        view.unmount();

        current = {...current, status: 'closing', open_games: 2};
        routes('/arenas/3');
        expect(await screen.findByTestId('arena-timing')).toHaveTextContent('final games being played: 2');
        expect(screen.getByTestId('arena-closing')).toBeInTheDocument();
        expect(screen.queryByTestId('arena-play')).toBeNull();
    });
});

describe('a custom Swiss\'s tie-breaks (47.3)', () => {
    it('a provisional rating in the table carries "?" (task 46.6)', async () => {
        const standings = [
            {place: 1, username: 'anna', score: 4, games: 2, wins: 2, fire: false, rating: 1500, provisional: true},
            {place: 2, username: 'bob', score: 2, games: 2, wins: 1, fire: false, rating: 1700, provisional: false},
        ];
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200,
            json: async () => ({...RUNNING, standings, me: null})} as Response)));
        routes('/arenas/3');
        const table = await screen.findByTestId('arena-standings');
        expect(table).toHaveTextContent('1500?');
        expect(table).not.toHaveTextContent('1700?');
        expect(screen.getAllByTitle('Provisional rating: it settles after the first 30 games.')).toHaveLength(1);
    });

    it('every row keeps the status slot, so the names stand in one column: a person\'s status, a bot\'s empty slot (owner request 23.12.2026)', async () => {
        const standings = [
            {place: null, username: 'QueenBot_C', bot: true, score: 6, games: 4, wins: 3, fire: false, rating: 1740},
            {place: 1, username: 'anna', bot: false, score: 4, games: 2, wins: 2, fire: false, rating: 1500},
        ];
        resetPresence();    // a batch timer an earlier test's fake clock left behind would hold the status request back
        vi.stubGlobal('fetch', vi.fn(async (url: string) => ({ok: true, status: 200,
            json: async () => (String(url).includes('/social/presence')
                ? {players: {anna: {status: 'online', game_id: null}}}
                : {...RUNNING, standings, me: null})} as Response)));
        routes('/arenas/3');
        const dot = await screen.findByTestId('presence-dot');
        const slots = screen.getAllByTestId('arena-status-slot');
        expect(slots).toHaveLength(2);
        expect(slots[0]).toBeEmptyDOMElement();
        expect(slots[1]).toContainElement(dot);
        expect(dot).toHaveAttribute('data-status', 'online');
        expect(dot).toHaveTextContent('online');
    });

    it('the table shows a column per tie-break in the organiser\'s order; a site arena none', async () => {
        const standings = [
            {place: 1, username: 'anna', score: 3, games: 2, wins: 1, fire: false, rating: 1500, tiebreaks: {sonneborn_berger: 1.75, wins: 1}},
            {place: 2, username: 'bob', score: 3, games: 2, wins: 1, fire: false, rating: 1500, tiebreaks: {sonneborn_berger: 0.75, wins: 1}},
        ];
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200,
            json: async () => ({...RUNNING, format: 'swiss', rounds: 5, current_round: 2, standings, me: null})} as Response)));
        const view = routes('/arenas/3');
        expect(await screen.findByTestId('arena-tb-sonneborn_berger-anna')).toHaveTextContent('1.75');
        expect(screen.getByTestId('arena-tb-sonneborn_berger-bob')).toHaveTextContent('0.75');
        const headers = Array.from(screen.getByTestId('arena-standings').querySelectorAll('th')).map((th) => th.textContent);
        expect(headers.indexOf('SB')).toBeLessThan(headers.indexOf('W'));
        // A wide window: the standings beside a side column that stays in view, rows a third lower (owner request 19.12).
        expect(screen.getByTestId('arena-body').className).toContain('xl:grid-cols-');
        expect(screen.getByTestId('arena-body')).toContainElement(screen.getByTestId('arena-standings'));
        expect(screen.getByTestId('arena-side')).toHaveClass('xl:sticky');
        expect(screen.getByTestId('arena-standings')).toHaveClass('data-table-compact');
        view.unmount();

        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200,
            json: async () => ({...RUNNING, standings: standings.map(({tiebreaks: _, ...row}) => row), me: null})} as Response)));
        routes('/arenas/3');
        expect(await screen.findByTestId('arena-standings')).toBeInTheDocument();
        expect(screen.queryByTestId('arena-tb-sonneborn_berger-anna')).toBeNull();
    });
});

describe('equal points (46.6)', () => {
    it('under the table the order that decides equal points is named; an unknown code is left out', async () => {
        const standings = [{place: 1, username: 'anna', score: 3, games: 2, wins: 1, fire: false, rating: 1500}];
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => ({...RUNNING, standings, me: null,
            tiebreaks: ['sonneborn_berger', 'performance', 'fewer_games', 'joined_first', 'unknown', 'constructor', 'toString']})} as Response)));
        routes('/arenas/3');
        expect((await screen.findByTestId('arena-tiebreaks')).textContent).toBe(
            'Equal points are decided by: Sonneborn–Berger, performance in this arena, fewer games, the earlier entry.');
    });

    it('an empty table says nothing about equal points', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => ({...RUNNING, standings: [], me: null,
            tiebreaks: ['performance']})} as Response)));
        routes('/arenas/3');
        expect(await screen.findByText('Nobody has joined yet.')).toBeInTheDocument();
        expect(screen.queryByTestId('arena-tiebreaks')).toBeNull();
    });
});

describe('berserk (33.3)', () => {
    it('the berserk rule is shown only where it is available', async () => {
        let current: Record<string, unknown> = {...RUNNING, berserk: true, open_games: 0, standings: [], me: null};
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => current} as Response)));
        const view = routes('/arenas/3');
        expect(await screen.findByTestId('arena-berserk-rule')).toHaveTextContent('Berserk');
        // The rules are a list of short points, the berserk one last (task 48.33).
        const points = within(screen.getByTestId('arena-rules')).getAllByRole('listitem');
        expect(points[0]).toHaveTextContent('Win: 2 points. Draw: 1.');
        expect(points[points.length - 1]).toBe(screen.getByTestId('arena-berserk-rule'));
        expect(points).toHaveLength(8);
        view.unmount();

        current = {...current, berserk: false};
        routes('/arenas/3');
        await screen.findByTestId('arena-timing');
        expect(screen.queryByTestId('arena-berserk-rule')).toBeNull();
    });
});

describe('conference schedule and reminders (33.4)', () => {
    const IN_TEN_MINUTES = new Date(Date.now() + 10 * 60_000).toISOString();
    const EVENING = {...RUNNING, id: 4, schedule_key: 'central:evening-5+3', base_time_ms: 300000, increment_ms: 3000,
        status: 'scheduled', starts_at: IN_TEN_MINUTES, conference: 'central', evening: true};

    it('the list shows the arena\'s conference and "evening"; an unknown conference does not get into the name', async () => {
        const arenas = [{...EVENING, players: 0}, {...RUNNING, conference: 'northern', players: 3},
            {...RUNNING, id: 5, conference: 'lunar', players: 0}];
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => ({arenas})} as Response)));
        routes('/arenas');
        // Visual pass, step 6: the conference is the row's second line, under the name.
        expect(await screen.findByTestId('arena-4-name')).toHaveTextContent(/^Evening arena 5\+3$/);
        expect(screen.getByTestId('arena-4-place')).toHaveTextContent(/^Central conference$/);
        expect(screen.getByTestId('arena-3-name')).toHaveTextContent(/^Arena 3\+2$/);
        expect(screen.getByTestId('arena-3-place')).toHaveTextContent(/^Northern conference$/);
        expect(screen.getByTestId('arena-5-name')).toHaveTextContent(/^Arena 3\+2$/);
        expect(screen.queryByTestId('arena-5-place')).toBeNull();
        // Grouped by status: running ones under "Now", the scheduled one under "Next".
        expect(screen.getByTestId('arenas-group-now')).toContainElement(screen.getByTestId('arena-3'));
        // Two columns of arenas on a wide window (owner request 19.12).
        expect(screen.getByTestId('arenas-group-now-list')).toHaveClass('xl:grid-cols-2');
        expect(screen.getByTestId('arenas-group-next')).toContainElement(screen.getByTestId('arena-4'));
        expect(screen.getByTestId('arenas-conference-note')).toHaveTextContent('five world conferences');
    });

    it('a long "Next" shows its first arenas and a button for the rest; "Now" is shown whole (visual step 21)', async () => {
        const running = Array.from({length: 8}, (_, i) => ({...RUNNING, id: 100 + i, players: 0}));
        const later = Array.from({length: 9}, (_, i) => ({...EVENING, id: 200 + i, players: 0}));
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => ({arenas: [...running, ...later]})} as Response)));
        routes('/arenas');
        await screen.findByTestId('arena-205');
        expect(screen.getByTestId('arena-107')).toBeInTheDocument();             // "now" is never cut
        expect(screen.queryByTestId('arena-206')).toBeNull();                    // the 7th upcoming waits behind the button
        expect(screen.queryByTestId('arenas-group-now-toggle')).toBeNull();
        const toggle = screen.getByTestId('arenas-group-next-toggle');
        expect(toggle).toHaveTextContent('Show all (9)');
        fireEvent.click(toggle);
        expect(screen.getByTestId('arena-208')).toBeInTheDocument();
        expect(toggle).toHaveTextContent('Show fewer');
        fireEvent.click(toggle);
        expect(screen.queryByTestId('arena-208')).toBeNull();
    });

    it('the lobby announcement: a short name and a timer to the start', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => ({arena: EVENING})} as Response)));
        render(<MemoryRouter><ArenaBanner/></MemoryRouter>);
        const banner = await screen.findByTestId('arena-banner');
        expect(banner).toHaveTextContent('Evening arena 5+3');
        expect(banner).not.toHaveTextContent('conference');
        expect(banner).toHaveTextContent(/starts in (10:00|9:5\d)/);
    });

    it('"remind" for a not yet started arena: a request, a mark and a cancellation', async () => {
        let reminder = false;
        const calls: string[] = [];
        vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
            const u = String(url);
            if (u.endsWith('/remind')) {
                calls.push(init?.method ?? 'GET');
                reminder = init?.method === 'POST';
                return {ok: true, status: 200, json: async () => ({reminder})} as Response;
            }
            return {ok: true, status: 200, json: async () => ({...EVENING, standings: [],
                me: {joined: false, waiting: false, current_game_id: null, reminder}})} as Response;
        }));
        routes('/arenas/4');
        const button = await screen.findByTestId('arena-remind');
        await act(async () => fireEvent.click(button));
        expect(await screen.findByTestId('arena-reminder-on')).toHaveTextContent('We will remind you before the start');
        expect(screen.queryByTestId('arena-remind')).toBeNull();
        await act(async () => fireEvent.click(screen.getByTestId('arena-reminder-off')));
        expect(await screen.findByTestId('arena-remind')).toBeInTheDocument();
        expect(calls).toEqual(['POST', 'DELETE']);
    });

    it('a running arena has no reminder; the notification leads to the arena page', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => ({...RUNNING, standings: [],
            me: {joined: true, waiting: false, current_game_id: null, reminder: false}})} as Response)));
        routes('/arenas/3');
        await screen.findByTestId('arena-play');
        expect(screen.queryByTestId('arena-remind')).toBeNull();

        const n = {id: 1, kind: 'arena_reminder', payload: {arena_id: 4, base_time_ms: 300000, increment_ms: 3000,
            starts_at: IN_TEN_MINUTES}, created_at: null, read: false} as AppNotification;
        expect(notificationLink(n)).toBe('/arenas/4');
        expect(notificationText(n, makeI18n('en').t)).toBe('Arena 5+3 is about to start');
        expect(notificationText(n, makeI18n('uk').t)).toBe('Арена 5+3 скоро почнеться');
        expect(notificationText(n, makeI18n('en').t)).toBe('Arena 5+3 is about to start');
    });

    it('a podium place (33.5): the text in both languages and a link to the arena', () => {
        const n = {id: 2, kind: 'arena_podium', payload: {arena_id: 9, place: 2, category: 'blitz'},
            created_at: null, read: false} as AppNotification;
        expect(notificationLink(n)).toBe('/arenas/9');
        expect(notificationText(n, makeI18n('en').t)).toBe('You took place 2 in the arena — congratulations!');
        expect(notificationText(n, makeI18n('uk').t)).toBe('Ви посіли 2 місце на арені — вітаємо!');
        expect(notificationText(n, makeI18n('en').t)).toBe('You took place 2 in the arena — congratulations!');
    });

    it('the legends week is open (26.1): the text with the event title in both languages and a link to the Time Machine', () => {
        const n = {id: 3, kind: 'legends_week', payload: {event_key: 'london_1851', starts_on: '2026-11-30'},
            created_at: null, read: false} as AppNotification;
        expect(notificationLink(n)).toBe('/time-machine');
        expect(notificationText(n, makeI18n('en').t)).toMatch(/^The legends week is open: .*1851/);
        expect(notificationText(n, makeI18n('uk').t)).toMatch(/^Тиждень легенд відкрито: .*1851/);
    });
});

describe('splits of an overfull arena (33.2)', () => {
    it('a name with a split; a player in another split — a move there', async () => {
        const fetchMock = vi.fn(async (url: string) => {
            const u = String(url);
            const body = u.endsWith('/arenas/3')
                ? {...RUNNING, division: 1, standings: [], me: {joined: false, waiting: false, current_game_id: null, division_arena_id: 9}}
                : {...RUNNING, id: 9, division: 2, parent_id: 3, standings: [],
                    me: {joined: true, waiting: false, current_game_id: null, division_arena_id: null}};
            return {ok: true, status: 200, json: async () => body} as Response;
        });
        vi.stubGlobal('fetch', fetchMock);
        render(
            <MemoryRouter initialEntries={['/arenas/3']}>
                <Routes><Route path="/arenas/:arenaId" element={<ArenaPage/>}/></Routes>
            </MemoryRouter>,
        );
        expect(await screen.findByRole('heading', {level: 1})).toHaveTextContent('Arena 3+2 · division 2');
        expect(fetchMock.mock.calls.some(([u]) => String(u).endsWith('/arenas/9'))).toBe(true);
    });
});

describe('monthly arena league', () => {
    const row = (place: number, username: string, score: number) => ({place, username, score, best: score, arenas: 1});
    const league = (category: string) => ({
        season: '2026-11', category, categories: ['bullet', 'blitz'], players: 3,
        table: category === 'blitz' ? [row(1, 'magnus', 12), row(2, 'hikaru', 9)] : [],
        me: category === 'blitz' ? row(7, 'me', 2) : null,
    });

    it('the table by category, one\'s own row below the first places, and an empty league', async () => {
        const fetchMock = vi.fn(async (url: string) => {
            const match = /league\?category=(\w+)/.exec(url);
            const body = match ? league(match[1]) : {arenas: []};
            return {ok: true, status: 200, json: async () => body} as Response;
        });
        vi.stubGlobal('fetch', fetchMock);
        routes('/arenas');
        expect(await screen.findByTestId('league-row-1')).toHaveTextContent('magnus');
        expect(screen.getByTestId('league-me')).toHaveTextContent('7');
        expect(screen.getByTestId('arena-league')).toHaveTextContent('Season 2026-11');
        await act(async () => fireEvent.click(screen.getByTestId('league-category-bullet')));
        expect(await screen.findByText('No arena games this month yet')).toBeInTheDocument();
        expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith('/arenas/league?category=bullet'))).toBe(true);
    });
});

describe('podium celebration', () => {
    afterEach(() => localStorage.clear());

    it('the final-results podium player sees the celebration once', async () => {
        vi.spyOn(soundEngine, 'playFanfare').mockImplementation(() => undefined);
        const body = {...RUNNING, id: 9, status: 'finished',
            standings: [{place: 1, username: 'me', score: 8, games: 4, wins: 4, fire: false, rating: 1600},
                {place: 2, username: 'magnus', score: 6, games: 3, wins: 3, fire: false, rating: 2800}],
            me: {joined: true, waiting: false, current_game_id: null, podium_place: 1}};
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => body} as Response)));
        const view = routes('/arenas/9');
        expect(await screen.findByTestId('tournament-celebration')).toBeInTheDocument();
        expect(screen.getByText('Place 1 of 2')).toBeInTheDocument();
        await act(async () => fireEvent.click(screen.getByTestId('celebration-close')));
        expect(screen.queryByTestId('tournament-celebration')).not.toBeInTheDocument();
        view.unmount();
        routes('/arenas/9');
        expect(await screen.findByTestId('arena-standings')).toBeInTheDocument();
        expect(screen.queryByTestId('tournament-celebration')).not.toBeInTheDocument();
    });

    it('a finished arena is loaded once and no longer polled (task 39.13)', async () => {
        const body = {...RUNNING, id: 11, status: 'finished', standings: [], summary: null,
            me: {username: 'me', joined: false, waiting: false, current_game_id: null, podium_place: null}};
        const fetchMock = vi.fn(async () => ({ok: true, status: 200, json: async () => body} as Response));
        vi.stubGlobal('fetch', fetchMock);
        routes('/arenas/11');
        expect(await screen.findByTestId('arena-page')).toBeInTheDocument();
        // The page can be in the DOM before the effect that clears the poll timer has run (task 39.27): settle first.
        await act(async () => {});
        const calls = fetchMock.mock.calls.length;
        await act(async () => {
            vi.advanceTimersByTime(30_000);
        });
        expect(fetchMock.mock.calls.length).toBe(calls);
    });

    it('did not play a single game — no results screen', async () => {
        const body = {...RUNNING, id: 10, status: 'finished', standings: [],
            me: {username: 'me', joined: true, waiting: false, current_game_id: null, podium_place: null}};
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => body} as Response)));
        routes('/arenas/10');
        expect(await screen.findByTestId('arena-page')).toBeInTheDocument();
        expect(screen.queryByTestId('tournament-celebration')).not.toBeInTheDocument();
    });

    it('a player who played outside the top three sees the results: one\'s own row in the table, the performance and the overall standings', async () => {
        const standing = (place: number, username: string, games: number) => ({
            place, username, score: 10 - place, games, wins: 1, fire: false, rating: 1500 + place, performance: 1700,
        });
        const body = {...RUNNING, id: 11, status: 'finished',
            standings: [standing(1, 'a', 4), standing(2, 'b', 4), standing(3, 'c', 4), standing(4, 'me', 3)],
            me: {username: 'me', joined: true, waiting: false, current_game_id: null, podium_place: null}};
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => body} as Response)));
        routes('/arenas/11');
        expect(await screen.findByTestId('celebration-title')).toHaveTextContent('Tournament finished');
        expect(screen.getByTestId('celebration-row-me')).toHaveAttribute('aria-current', 'true');
        expect(screen.getByTestId('celebration-detail-me')).toHaveTextContent('perf. 1700');
        expect(screen.getByText('Place 4 of 4')).toBeInTheDocument();
    });
});

describe('an arena of a player tournament (owner report 13.12.2026)', () => {
    const EVENT_ARENA = {...RUNNING, status: 'scheduled', format: 'swiss', rounds: 5, current_round: 0, standings: [], event_id: 12};

    it('a player who entered can leave it from the table page', async () => {
        const calls: string[] = [];
        let left = false;
        vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
            calls.push(`${init?.method ?? 'GET'} ${String(url)}`);
            if (String(url).endsWith('/events/12/leave')) {
                left = true;
                return {ok: true, status: 200, json: async () => ({})} as Response;
            }
            return {ok: true, status: 200, json: async () => ({
                ...EVENT_ARENA, me: {joined: !left, waiting: false, current_game_id: null},
            })} as Response;
        }));
        routes('/arenas/3');
        fireEvent.click(await screen.findByTestId('arena-event-leave'));
        await vi.waitFor(() => expect(calls.some((c) => c.startsWith('POST') && c.endsWith('/events/12/leave'))).toBe(true));
        await vi.waitFor(() => expect(screen.queryByTestId('arena-event-leave')).toBeNull());
    });

    it('one who left after the start sees so, with the way to the tournament page, and no "Leave" button', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => ({
            ...EVENT_ARENA, status: 'running', current_round: 2,
            me: {joined: true, withdrawn: true, waiting: false, current_game_id: null},
        })} as Response)));
        routes('/arenas/3');
        expect(await screen.findByTestId('arena-event-left')).toHaveTextContent('You have left this tournament');
        expect(screen.queryByTestId('arena-event-leave')).toBeNull();
        expect(screen.getByRole('link', {name: 'Tournament page'})).toHaveAttribute('href', '/events/12');
    });
});

describe('leaving a site arena (owner report 13.12.2026)', () => {
    it('a participant leaves; one who left sees so and may come back', async () => {
        const calls: string[] = [];
        let state: 'in' | 'left' = 'in';
        vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
            const method = init?.method ?? 'GET';
            calls.push(`${method} ${String(url)}`);
            if (method === 'POST' && String(url).endsWith('/arenas/3/leave')) state = 'left';
            if (method === 'POST' && String(url).endsWith('/arenas/3/join')) {
                state = 'in';
                return {ok: true, status: 200, json: async () => ({joined: true, arena_id: 3})} as Response;
            }
            return {ok: true, status: 200, json: async () => ({
                ...RUNNING, standings: [],
                me: {joined: true, withdrawn: state === 'left', waiting: false, current_game_id: null},
            })} as Response;
        }));
        routes('/arenas/3');
        fireEvent.click(await screen.findByTestId('arena-leave'));
        expect(await screen.findByTestId('arena-left')).toHaveTextContent('You have left this arena');
        expect(screen.queryByTestId('arena-leave')).toBeNull();
        expect(screen.queryByTestId('arena-play')).toBeNull();

        fireEvent.click(screen.getByTestId('arena-come-back'));
        expect(await screen.findByTestId('arena-leave')).toBeInTheDocument();
        expect(calls.some((c) => c.startsWith('POST') && c.endsWith('/arenas/3/join'))).toBe(true);
    });
});

describe('the standings are the main content (owner request 13.12.2026)', () => {
    const STANDINGS = [
        {place: 1, username: 'leader', rating: 1900, score: 9, games: 5, sheet: []},
        {place: 2, username: 'me1', rating: 1500, score: 6, games: 4, sheet: []},
        {place: 3, username: 'third', rating: 1400, score: 2, games: 3, sheet: []},
    ];

    function serve() {
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => ({
            ...RUNNING, standings: STANDINGS,
            me: {username: 'me1', joined: true, withdrawn: false, waiting: false, current_game_id: null},
        })}) as Response));
    }

    it('marks the player\'s row, names the place and puts the table above the rules', async () => {
        serve();
        routes('/arenas/3');
        const mine = await screen.findByTestId('arena-my-row');
        expect(mine).toHaveTextContent('me1');
        expect(mine).toHaveAttribute('aria-current', 'true');
        expect(screen.getByTestId('arena-my-place')).toHaveTextContent('Your place: 2 of 3, 6 pts');
        const table = screen.getByTestId('arena-standings');
        const rules = screen.getByTestId('arena-rules');
        expect(table.compareDocumentPosition(rules) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    });

    it('bots keep their rows without a number; the place and its total count people only (task 39.48)', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => ({
            ...RUNNING, standings: [
                {place: null, username: 'HouseBot', bot: true, rating: 2000, score: 12, games: 6, sheet: []},
                {place: 1, username: 'me1', rating: 1500, score: 6, games: 4, sheet: []},
                {place: 2, username: 'third', rating: 1400, score: 2, games: 3, sheet: []},
            ],
            me: {username: 'me1', joined: true, withdrawn: false, waiting: false, current_game_id: null},
        })}) as Response));
        routes('/arenas/3');
        expect(await screen.findByTestId('arena-my-place')).toHaveTextContent('Your place: 1 of 2, 6 pts');
        const rows = Array.from(screen.getByTestId('arena-standings').querySelectorAll('tbody tr'));
        expect(rows.map((r) => r.querySelector('td')?.textContent)).toEqual(['', '1', '2']);
    });

    it('a child hidden from the viewer keeps the page: an anonymous row without a rating (task 39.191)', async () => {
        // The server masks such a row (kid_mode.mask_hidden_players): no name, rating null, hidden true. The answer's shape
        // check (task 48.16) refused a null rating, so the whole page failed for every stranger while a child played.
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => ({
            ...RUNNING, standings: [
                {place: 1, username: 'me1', rating: 1500, score: 6, games: 4, sheet: [2, 4]},
                {place: 2, username: null, hidden: true, rating: null, provisional: null, performance: null,
                    conference: null, score: 4, games: 2, sheet: [2, 2]},
            ],
            me: {username: 'me1', joined: true, withdrawn: false, waiting: false, current_game_id: null},
        })}) as Response));
        routes('/arenas/3');
        expect(await screen.findByTestId('arena-my-place')).toHaveTextContent('Your place: 1 of 2, 6 pts');
        const rows = Array.from(screen.getByTestId('arena-standings').querySelectorAll('tbody tr'));
        expect(rows[1]).toHaveTextContent('Hidden player');
        expect(rows[1]).not.toHaveTextContent('null');
    });

    it('back from a game, the page scrolls to the player\'s row once', async () => {
        serve();
        const scroll = vi.fn();
        const original = HTMLElement.prototype.scrollIntoView;
        HTMLElement.prototype.scrollIntoView = scroll;
        try {
            render(
                <MemoryRouter initialEntries={[{pathname: '/arenas/3', state: {fromGame: true}}]}>
                    <Routes><Route path="/arenas/:arenaId" element={<ArenaPage/>}/></Routes>
                </MemoryRouter>,
            );
            await screen.findByTestId('arena-my-row');
            await act(async () => {
                await vi.advanceTimersByTimeAsync(6000);                     // a refresh re-renders the row
            });
            expect(scroll).toHaveBeenCalledTimes(1);
            expect(scroll).toHaveBeenCalledWith({block: 'center'});
        } finally {
            HTMLElement.prototype.scrollIntoView = original;
        }
    });

    // Task 48.23 (owner, 15.12.2026): the board takes the player back after an arena game and the search goes on by itself.
    function serveCountingReady(me: Record<string, unknown>, arena: Record<string, unknown> = {}) {
        const ready: string[] = [];
        vi.stubGlobal('fetch', vi.fn(async (url: string) => {
            const u = String(url);
            if (u.endsWith('/ready')) ready.push(u);
            const body = u.endsWith('/ready') ? {waiting: true} : u.endsWith('/leave-waiting') ? {waiting: false}
                : {...RUNNING, ...arena, standings: STANDINGS,
                    me: {username: 'me1', joined: true, withdrawn: false, waiting: false, current_game_id: null, ...me}};
            return {ok: true, status: 200, json: async () => body} as unknown as Response;
        }));
        return ready;
    }

    function openFromGame(state: Record<string, unknown>) {
        render(
            <MemoryRouter initialEntries={[{pathname: '/arenas/3', state}]}>
                <Routes><Route path="/arenas/:arenaId" element={<ArenaPage/>}/></Routes>
            </MemoryRouter>,
        );
    }

    it('back from a game by itself, a timed arena looks for the next opponent without a click', async () => {
        const ready = serveCountingReady({});
        openFromGame({fromGame: true, autoSearch: true});
        expect(await screen.findByTestId('arena-searching')).toBeInTheDocument();
        expect(screen.queryByTestId('arena-play')).toBeNull();
        await act(async () => { await vi.advanceTimersByTimeAsync(WAIT_POLL_MS + 100); });
        expect(ready.length).toBeGreaterThanOrEqual(2);
    });

    it('the search is a "be ready" banner whose Pause leaves the line until Play', async () => {
        const ready = serveCountingReady({});
        openFromGame({fromGame: true, autoSearch: true});
        const banner = await screen.findByTestId('arena-ready-banner');
        expect(banner).toHaveTextContent('Pairing — be ready!');
        expect(banner).toHaveTextContent('The game opens by itself as soon as an opponent is found.');
        expect(screen.queryByTestId('arena-paused')).toBeNull();
        fireEvent.click(screen.getByTestId('arena-pause-search'));
        expect(screen.queryByTestId('arena-ready-banner')).toBeNull();
        expect(screen.getByTestId('arena-paused')).toHaveTextContent('Paused: no new opponent until you press Play.');
        const leaves = vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith('/leave-waiting'));
        expect(leaves.length).toBeGreaterThanOrEqual(1);
        const asked = ready.length;
        await act(async () => { await vi.advanceTimersByTimeAsync(3 * WAIT_POLL_MS); });
        expect(ready.length).toBe(asked);                     // paused: no more asking
        fireEvent.click(screen.getByTestId('arena-play'));
        expect(await screen.findByTestId('arena-ready-banner')).toBeInTheDocument();
        expect(screen.queryByTestId('arena-paused')).toBeNull();
        await act(async () => { await vi.advanceTimersByTimeAsync(WAIT_POLL_MS + 100); });
        expect(ready.length).toBeGreaterThan(asked);
    });

    it('back from a game by the button alone (no autoSearch), the page only shows the place', async () => {
        const ready = serveCountingReady({});
        openFromGame({fromGame: true});
        expect(await screen.findByTestId('arena-play')).toBeInTheDocument();
        expect(screen.getByTestId('arena-paused')).toBeInTheDocument();
        await act(async () => { await vi.advanceTimersByTimeAsync(WAIT_POLL_MS + 100); });
        expect(ready).toEqual([]);
    });

    it('a player who left the arena and a round format are not put into a search', async () => {
        const left = serveCountingReady({withdrawn: true});
        openFromGame({fromGame: true, autoSearch: true});
        await screen.findByTestId('arena-my-row');
        await act(async () => { await vi.advanceTimersByTimeAsync(WAIT_POLL_MS + 100); });
        expect(left).toEqual([]);
        expect(screen.queryByTestId('arena-searching')).toBeNull();
    });

    it('a Swiss arena is paired by rounds: no search either', async () => {
        const ready = serveCountingReady({}, {format: 'swiss'});
        openFromGame({fromGame: true, autoSearch: true});
        await screen.findByTestId('arena-my-row');
        await act(async () => { await vi.advanceTimersByTimeAsync(WAIT_POLL_MS + 100); });
        expect(ready).toEqual([]);
    });

    it('opened from the list, the page does not jump', async () => {
        serve();
        const scroll = vi.fn();
        const original = HTMLElement.prototype.scrollIntoView;
        HTMLElement.prototype.scrollIntoView = scroll;
        try {
            routes('/arenas/3');
            await screen.findByTestId('arena-my-row');
            expect(scroll).not.toHaveBeenCalled();
        } finally {
            HTMLElement.prototype.scrollIntoView = original;
        }
    });
});
