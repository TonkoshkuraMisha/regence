// Custom tournament pages (task 47.5b): the list's tabs, the page's actions as the card allows them - entering with the
// code of a code tournament, check-in, a requested bye, the organiser's code and cancel - and the arena page sending a
// player of a custom tournament to the tournament's page instead of its own "Join". Task 47.5: the organiser removes a
// player with a reason after confirming, the log is shown to whoever the actions concern, a removed player is told.
// Task 47.3c: the organiser of a Swiss keeps two players apart and lets them meet again; the log names nobody.
import {fireEvent, render, screen, waitFor} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {setToken} from '../../../services/authToken';
import {EventPage, EventsPage} from '../EventPages';
import {ArenaPage} from '../../arena/ArenaPages';

const START = new Date(Date.now() + 2 * 3600_000).toISOString();
const ARENA = {id: 40, schedule_key: null, format: 'swiss', rounds: 5, current_round: 0, base_time_ms: 180000, increment_ms: 2000,
    starts_at: START, ends_at: START, status: 'scheduled'};
const ME = {joined: false, organizer: false, may_enter: true, needs_code: false, checked_in: false, withdrawn: false,
    checkin_open: false, skip_round: null, requested_byes: 0, removed: false};
const CARD = {id: 7, title: 'Club Friday', description: '', audience: 'open', max_players: 16, players: 3, organizer_id: 1,
    organizer: 'coach', checkin_minutes: 0, late_rounds: 2, round_gap_s: 0, next_round_at: null, cancelled: false,
    arena: ARENA, me: ME};

type Reply = {path: string; method: string; body: unknown};

/** The organiser's list and log by default (task 47.5): none; a test passes its own. */
const SIDE = {log: {entries: []}, players: {players: []}};

function serve(answer: (call: Reply) => unknown, side: Partial<typeof SIDE> = {}) {
    const calls: Reply[] = [];
    const lists = {...SIDE, ...side};
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
        const call = {path: String(url).replace(/^.*\/api\/v1/, ''), method: init.method ?? 'GET',
            body: init.body ? JSON.parse(String(init.body)) : undefined};
        calls.push(call);
        const listed = call.method === 'GET' && /\/(log|players)$/.exec(call.path);
        const body = listed ? lists[listed[1] as keyof typeof SIDE] : answer(call);
        return {ok: true, status: 200, json: async () => body} as Response;
    }));
    return calls;
}

function at(path: string) {
    return render(
        <MemoryRouter initialEntries={[path]}>
            <Routes>
                <Route path="/events" element={<EventsPage/>}/>
                <Route path="/events/:eventId" element={<EventPage/>}/>
                <Route path="/arenas/:arenaId" element={<ArenaPage/>}/>
            </Routes>
        </MemoryRouter>,
    );
}

beforeEach(() => setToken('jwt'));
afterEach(() => {
    setToken(null);
    vi.unstubAllGlobals();
});

describe('custom tournament pages', () => {
    it('the rules name the tie-breaks in the organiser\'s order (task 47.3)', async () => {
        serve(() => ({...CARD, tiebreaks: ['sonneborn_berger', 'wins']}));
        at('/events/7');
        expect(await screen.findByTestId('event-tiebreaks')).toHaveTextContent('Equal points are decided by: Sonneborn–Berger, Wins');
    });

    it('the list asks for each tab', async () => {
        const calls = serve(() => ({events: [CARD]}));
        at('/events');
        expect(await screen.findByTestId('event-7')).toHaveTextContent('Club Friday');
        fireEvent.click(screen.getByTestId('events-tab-for_me'));
        await waitFor(() => expect(calls.map((c) => c.path)).toContain('/events?scope=for_me'));
    });

    it('a code tournament asks for the code and sends it', async () => {
        const calls = serve((call) => (call.method === 'POST'
            ? {...CARD, me: {...ME, joined: true, may_enter: false}} : {...CARD, audience: 'code', me: {...ME, needs_code: true}}));
        at('/events/7');
        fireEvent.change(await screen.findByTestId('event-code'), {target: {value: 'ab12cd34'}});
        fireEvent.click(screen.getByTestId('event-join'));
        await waitFor(() => expect(calls.find((c) => c.method === 'POST')).toMatchObject(
            {path: '/events/7/join', body: {code: 'ab12cd34'}}));
        expect(await screen.findByTestId('event-leave')).toBeInTheDocument();
    });

    it('a joined player confirms presence and asks to sit out a round', async () => {
        const joined = {...ME, joined: true, may_enter: false, checkin_open: true};
        const calls = serve((call) => {
            if (call.path.endsWith('/check-in')) return {...CARD, me: {...joined, checked_in: true}};
            if (call.path.endsWith('/skip')) return {...CARD, me: {...joined, checked_in: true, skip_round: 1}};
            return {...CARD, checkin_minutes: 10, me: joined};
        });
        at('/events/7');
        fireEvent.click(await screen.findByTestId('event-checkin'));
        expect(await screen.findByTestId('event-checked-in')).toBeInTheDocument();
        fireEvent.click(screen.getByTestId('event-skip'));
        expect(await screen.findByTestId('event-skipping')).toHaveTextContent('1');
        expect(calls.filter((c) => c.method === 'POST').map((c) => c.path)).toEqual(['/events/7/check-in', '/events/7/skip']);
    });

    it('the organiser sees the code to share and cancels', async () => {
        const calls = serve((call) => (call.method === 'POST' ? {...CARD, cancelled: true}
            : {...CARD, audience: 'code', entry_code: 'AB12CD34', me: {...ME, organizer: true, joined: true, may_enter: false}}));
        at('/events/7');
        expect(await screen.findByTestId('event-entry-code')).toHaveTextContent('AB12CD34');
        fireEvent.click(screen.getByTestId('event-cancel'));
        expect(await screen.findByTestId('event-cancelled')).toBeInTheDocument();
        expect(calls.some((c) => c.path === '/events/7/cancel')).toBe(true);
    });

    it('the organiser removes a player with the chosen reason after confirming', async () => {
        const organiser = {...ME, organizer: true, joined: true, may_enter: false};
        const confirm = vi.fn(() => true);
        vi.stubGlobal('confirm', confirm);
        const calls = serve(() => ({...CARD, me: organiser}), {
            players: {players: [{entry: 31, username: 'rook', withdrawn: false, checked_in: false},
                {entry: 32, username: null, hidden: true, withdrawn: true, checked_in: false}]},
            log: {entries: [{kind: 'created', at: START, username: null, reason: null}]},
        });
        at('/events/7');
        expect(await screen.findByTestId('event-players')).toHaveTextContent('Hidden player');
        expect(screen.queryByTestId('event-remove-32')).toBeNull();          // already out: nothing to remove
        expect(screen.getByTestId('event-log')).toHaveTextContent('Tournament announced');
        fireEvent.change(screen.getByTestId('event-reason-31'), {target: {value: 'conduct'}});
        fireEvent.click(screen.getByTestId('event-remove-31'));
        await waitFor(() => expect(calls.find((c) => c.method === 'POST')).toMatchObject(
            {path: '/events/7/remove', body: {entry: 31, reason: 'conduct'}}));
        expect(confirm).toHaveBeenCalledWith(expect.stringContaining('rook'));
    });

    it('the organiser of a Swiss keeps two players apart and lets them meet again (task 47.3c)', async () => {
        const organiser = {...ME, organizer: true, joined: true, may_enter: false};
        const players = [{entry: 31, username: 'rook', withdrawn: false, checked_in: false},
            {entry: 33, username: 'knight', withdrawn: false, checked_in: false},
            {entry: 34, username: 'gone', withdrawn: true, checked_in: false}];
        // The server's state: a pair action changes it, and the list read again after the action shows it.
        const roster: {players: typeof players; forbidden_pairs: number[][]; forbidden_max: number} =
            {players, forbidden_pairs: [], forbidden_max: 10};
        const calls = serve((call) => {
            if (call.path === '/events/7/forbidden-pairs') roster.forbidden_pairs = [[31, 33]];
            else if (call.path === '/events/7/forbidden-pairs/remove') roster.forbidden_pairs = [];
            else return {...CARD, me: organiser};
            return {...roster};
        }, {
            players: roster as never,
            log: {entries: [{kind: 'pair_forbidden', at: START, username: null, reason: null}]} as never,
        });
        at('/events/7');
        expect(await screen.findByTestId('event-forbidden')).toHaveTextContent('0 of 10');
        expect(screen.getByTestId('event-log')).toHaveTextContent('A pair of players kept apart');
        const first = screen.getByTestId('event-forbid-first');
        expect(first).not.toHaveTextContent('gone');                            // withdrawn: no longer paired anyway
        expect(screen.getByTestId('event-forbid')).toBeDisabled();
        fireEvent.change(first, {target: {value: '31'}});
        fireEvent.change(screen.getByTestId('event-forbid-second'), {target: {value: '33'}});
        fireEvent.click(screen.getByTestId('event-forbid'));
        expect(await screen.findByTestId('event-pair-31-33')).toHaveTextContent('rook — knight');
        expect(calls.find((c) => c.method === 'POST')).toMatchObject(
            {path: '/events/7/forbidden-pairs', body: {first: 31, second: 33}});
        fireEvent.click(screen.getByTestId('event-allow-31-33'));
        await waitFor(() => expect(screen.queryByTestId('event-pair-31-33')).toBeNull());
        expect(calls.filter((c) => c.method === 'POST').at(-1)).toMatchObject(
            {path: '/events/7/forbidden-pairs/remove', body: {first: 31, second: 33}});
    });

    it('a full list offers no new pair, and an arena has none at all (task 47.3c)', async () => {
        const organiser = {...ME, organizer: true, joined: true, may_enter: false};
        const players = [{entry: 31, username: 'rook', withdrawn: false, checked_in: false},
            {entry: 33, username: 'knight', withdrawn: false, checked_in: false}];
        serve(() => ({...CARD, me: organiser}),
            {players: {players, forbidden_pairs: [[31, 33]], forbidden_max: 1} as never});
        const {unmount} = at('/events/7');
        expect(await screen.findByTestId('event-pair-31-33')).toBeInTheDocument();
        expect(screen.queryByTestId('event-forbid')).toBeNull();
        unmount();
        vi.unstubAllGlobals();
        serve(() => ({...CARD, arena: {...ARENA, format: 'arena'}, me: organiser}), {players: {players} as never});
        at('/events/7');
        expect(await screen.findByTestId('event-organizer')).toBeInTheDocument();
        expect(screen.queryByTestId('event-forbidden')).toBeNull();
    });

    it('nothing is removed when the organiser does not confirm', async () => {
        vi.stubGlobal('confirm', vi.fn(() => false));
        const calls = serve(() => ({...CARD, me: {...ME, organizer: true, joined: true, may_enter: false}}),
            {players: {players: [{entry: 31, username: 'rook', withdrawn: false, checked_in: false}]}});
        at('/events/7');
        fireEvent.click(await screen.findByTestId('event-remove-31'));
        await waitFor(() => expect(calls.filter((c) => c.path === '/events/7/players').length).toBeGreaterThan(0));
        expect(calls.some((c) => c.method === 'POST')).toBe(false);
    });

    it('the log tells the players who the site withdrew after no-shows (task 47.5e)', async () => {
        serve(() => ({...CARD, me: {...ME, joined: true}}), {
            log: {entries: [{kind: 'withdrawn', at: START, username: 'rook', reason: 'no_show'}]},
        });
        at('/events/7');
        expect(await screen.findByTestId('event-log')).toHaveTextContent('rook withdrawn automatically: No-show');
    });

    it('a removed player is told why and sees no way back in', async () => {
        const calls = serve(() => ({...CARD, me: {...ME, may_enter: false, removed: true}}), {
            log: {entries: [{kind: 'removed', at: START, username: 'rook', reason: 'no_show'}]},
        });
        at('/events/7');
        expect(await screen.findByTestId('event-removed')).toBeInTheDocument();
        expect(await screen.findByTestId('event-log')).toHaveTextContent('rook removed: No-show');
        expect(screen.queryByTestId('event-join')).toBeNull();
        expect(calls.some((c) => c.path === '/events/7/players')).toBe(false);   // the list is the organiser's only
    });

    it('a stranger does not ask for the log', async () => {
        const calls = serve(() => CARD);
        at('/events/7');
        await screen.findByTestId('event-join');
        expect(calls.some((c) => c.path.endsWith('/log'))).toBe(false);
    });

    it('the arena page of a custom tournament sends the player to the tournament page', async () => {
        serve(() => ({...ARENA, standings: [], conferences: [], me: {joined: false, waiting: false, current_game_id: null},
            event_id: 7}));
        at('/arenas/40');
        expect(await screen.findByTestId('arena-event-link')).toHaveAttribute('href', '/events/7');
        expect(screen.queryByTestId('arena-join')).toBeNull();
    });
});


describe('custom tournament pages after their review', () => {
    it('an unknown address says so and offers the way back', async () => {
        serve(() => ({}));
        at('/events/abc');
        expect(await screen.findByRole('alert')).toBeInTheDocument();
        expect(screen.getByRole('link')).toHaveAttribute('href', '/events');
    });

    it('a double click sends one request', async () => {
        let release: (value: unknown) => void = () => undefined;
        const calls: string[] = [];
        vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
            calls.push(`${init.method ?? 'GET'} ${String(url)}`);
            if (init.method === 'POST') await new Promise((resolve) => { release = resolve; });
            return {ok: true, status: 200, json: async () => CARD} as Response;
        }));
        at('/events/7');
        const join = await screen.findByTestId('event-join');
        fireEvent.click(join);
        fireEvent.click(join);
        release(undefined);
        await waitFor(() => expect(calls.filter((c) => c.startsWith('POST'))).toHaveLength(1));
    });

    it('the list shows loading, not "nothing here", before its answer', async () => {
        serve(() => ({events: []}));
        at('/events');
        expect(screen.getByTestId('events-loading')).toBeInTheDocument();
        expect(await screen.findByTestId('events-empty')).toBeInTheDocument();
    });

    it('a broken tournament card is a message on the page, not a page drawn from it (task 48.16)', async () => {
        serve(() => ({...CARD, me: {...ME, may_enter: 'yes'}}));
        at('/events/7');
        expect(await screen.findByText(/The server sent an unexpected answer/)).toBeInTheDocument();
        expect(screen.queryByTestId('event-join')).toBeNull();
    });

    it('an empty list invites a signed-in player to announce a tournament (visual pass, step 8)', async () => {
        serve(() => ({events: []}));
        at('/events');
        expect(await screen.findByTestId('events-empty-new')).toHaveAttribute('href', '/events/new');
        expect(screen.getByRole('tablist')).toBeInTheDocument();
    });

    it('a visitor sees no lone tab, and the empty list offers to sign in', async () => {
        setToken(null);
        serve(() => ({events: []}));
        at('/events');
        expect(await screen.findByTestId('events-empty-sign-in')).toBeInTheDocument();
        expect(screen.queryByTestId('events-empty-new')).toBeNull();
        expect(screen.queryByRole('tablist')).toBeNull();
    });
});
