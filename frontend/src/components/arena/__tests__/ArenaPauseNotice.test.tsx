// --- FILE: frontend/src/components/arena/__tests__/ArenaPauseNotice.test.tsx ---
// The warning before another game for a player in a running arena (task 48.24, step 3; owner decision 16.12.2026 -
// allowed, with a warning): named from GET /arenas/mine, with the way back; nothing for a guest, for no arena or a failed
// request; on the bot tournament pages, not on the arena list.
import {act, render, screen, waitFor} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {ArenaPauseNotice} from '../ArenaPages';
import {TournamentTabs} from '../../nav/TournamentTabs';
import {clearToken, setToken} from '../../../services/authToken';
import {mockFetchRouter} from '../../../test/mocks';

const RUNNING = {arena: {id: 41, schedule_key: null, format: 'arena', status: 'running', base_time_ms: 180_000, increment_ms: 0,
    starts_at: new Date().toISOString(), ends_at: new Date(Date.now() + 3_600_000).toISOString(), players: 6}};

afterEach(() => {
    vi.unstubAllGlobals();
    clearToken();
});

describe('ArenaPauseNotice', () => {
    it('names the running arena and leads back to it', async () => {
        setToken('jwt');
        vi.stubGlobal('fetch', mockFetchRouter({'/arenas/mine': () => RUNNING}));
        render(<MemoryRouter><ArenaPauseNotice/></MemoryRouter>);
        expect(await screen.findByTestId('arena-pause-notice')).toHaveTextContent('A game here pauses it');
        expect(screen.getByTestId('arena-pause-back')).toHaveAttribute('href', '/arenas/41');
    });

    it('a guest asks nothing; no arena shows nothing', async () => {
        const fetchMock = mockFetchRouter({'/arenas/mine': () => ({arena: null})});
        vi.stubGlobal('fetch', fetchMock);
        const {unmount} = render(<MemoryRouter><ArenaPauseNotice/></MemoryRouter>);
        expect(fetchMock).not.toHaveBeenCalled();
        unmount();
        setToken('jwt');
        render(<MemoryRouter><ArenaPauseNotice/></MemoryRouter>);
        await waitFor(() => expect(fetchMock).toHaveBeenCalled());
        expect(screen.queryByTestId('arena-pause-notice')).toBeNull();
    });

    it('a page opened before the session is restored asks once the session is there', async () => {
        vi.stubGlobal('fetch', mockFetchRouter({'/arenas/mine': () => RUNNING}));
        render(<MemoryRouter><ArenaPauseNotice/></MemoryRouter>);
        expect(screen.queryByTestId('arena-pause-notice')).toBeNull();
        act(() => setToken('jwt'));
        expect(await screen.findByTestId('arena-pause-notice')).toBeInTheDocument();
        act(() => clearToken());
        expect(screen.queryByTestId('arena-pause-notice')).toBeNull();
    });

    it('an answer that arrives after sign-out shows nothing (cold audit 16.12)', async () => {
        let answer: (response: Response) => void = () => {};
        vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>((resolve) => { answer = resolve; })));
        setToken('jwt');
        render(<MemoryRouter><ArenaPauseNotice/></MemoryRouter>);
        act(() => clearToken());
        await act(async () => answer(new Response(JSON.stringify(RUNNING), {
            status: 200, headers: {'Content-Type': 'application/json'},
        })));
        expect(screen.queryByTestId('arena-pause-notice')).toBeNull();
    });

    it('stands on the bot tournament pages, not on the arena list', async () => {
        setToken('jwt');
        vi.stubGlobal('fetch', mockFetchRouter({'/arenas/mine': () => RUNNING}));
        render(<MemoryRouter initialEntries={['/tournaments']}><TournamentTabs signedIn kidMode={false}/></MemoryRouter>);
        expect(await screen.findByTestId('arena-pause-notice')).toBeInTheDocument();
    });

    it('not on the arena list itself', async () => {
        setToken('jwt');
        const fetchMock = mockFetchRouter({'/arenas/mine': () => RUNNING});
        vi.stubGlobal('fetch', fetchMock);
        render(<MemoryRouter initialEntries={['/arenas']}><TournamentTabs signedIn kidMode={false}/></MemoryRouter>);
        expect(screen.getByTestId('tournament-tabs')).toBeInTheDocument();
        expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/arenas/mine'))).toBe(false);
    });
});
