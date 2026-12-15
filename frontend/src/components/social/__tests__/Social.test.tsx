// Players and notifications (task 17.1): the bell, player search, following and a challenge in the profile.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter, Route, Routes, useLocation} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {setToken} from '../../../services/authToken';
import {resetPresence} from '../../../services/presence';
import {setKidModeOn} from '../../../services/kidMode';
import {NotificationBell, PlayerSearch} from '../SocialHeader';
import {ProfileSocial} from '../ProfileSocial';

const INBOX = {
    unread: 2,
    items: [
        {id: 2, kind: 'challenge', payload: {from: 'magnus', code: 'abc123', base_time_ms: 300000, increment_ms: 2000, rated: true},
            created_at: '2026-11-15T10:00:00Z', read: false},
        {id: 1, kind: 'tournament_round', payload: {tournament_id: 7, round: 2}, created_at: '2026-11-15T09:00:00Z', read: false},
    ],
};

function Probe() {
    const location = useLocation();
    return <pre data-testid="probe">{location.pathname}{JSON.stringify(location.state)}</pre>;
}

function routes(element: React.ReactNode) {
    return (
        <MemoryRouter initialEntries={['/x']}>
            <Routes>
                <Route path="/x" element={element}/>
                <Route path="*" element={<Probe/>}/>
            </Routes>
        </MemoryRouter>
    );
}

beforeEach(() => {
    setToken('jwt');
    vi.useFakeTimers({shouldAdvanceTime: true});
});
afterEach(() => {
    resetPresence();   // a batch timer made under fake timers must not outlive the test
    setToken(null);
    vi.useRealTimers();
    vi.unstubAllGlobals();
});

describe('bell', () => {
    it('the unread counter, texts, marking as read and following a notification', async () => {
        const fetchMock = vi.fn(async (url: string, init?: RequestInit) => ({
            ok: true, status: 200,
            json: async () => (String(url).endsWith('/messages/unread') ? {unread: 0}
                : init?.method === 'POST' ? {...INBOX, unread: 0, items: INBOX.items.map((n) => ({...n, read: true}))} : INBOX),
        } as Response));
        vi.stubGlobal('fetch', fetchMock);
        render(routes(<NotificationBell/>));
        expect(await screen.findByTestId('notification-badge')).toHaveTextContent('2');
        await act(async () => fireEvent.click(screen.getByTestId('notification-bell')));
        expect(screen.getByTestId('notification-list')).toHaveTextContent('magnus challenges you to a game (5+2)');
        expect(screen.getByTestId('notification-list')).toHaveTextContent('Round 2: your game is ready');
        expect(fetchMock.mock.calls.some(([u, init]) => String(u).endsWith('/notifications/read') && init?.method === 'POST')).toBe(true);
        expect(screen.queryByTestId('notification-badge')).toBeNull();
        fireEvent.click(screen.getByText(/magnus challenges/));
        expect(screen.getByTestId('probe')).toHaveTextContent('/challenge/abc123');
    });

    it('a broken inbox leaves the bell as it was instead of breaking the header (task 48.16)', async () => {
        vi.stubGlobal('fetch', vi.fn(async (url: string) => {
            const body = String(url).endsWith('/social/notifications') ? {unread: 2} : {unread: 0};
            return {ok: true, status: 200, json: async () => body} as Response;
        }));
        render(routes(<NotificationBell/>));
        await act(async () => undefined);
        expect(screen.queryByTestId('notification-badge')).toBeNull();
        await act(async () => fireEvent.click(screen.getByTestId('notification-bell')));
        expect(screen.getByTestId('notification-list')).toHaveTextContent('No notifications');
    });

    it('polling the server on a timer', async () => {
        const fetchMock = vi.fn(async () => ({ok: true, status: 200, json: async () => ({unread: 0, items: []})} as Response));
        vi.stubGlobal('fetch', fetchMock);
        render(routes(<NotificationBell/>));
        await act(async () => undefined);
        const before = fetchMock.mock.calls.length;
        await act(async () => {
            vi.advanceTimersByTime(30_000);
        });
        expect(fetchMock.mock.calls.length).toBeGreaterThan(before);
    });
});

describe('player search', () => {
    it('searches from two letters, shows "online" and leads to the profile', async () => {
        const fetchMock = vi.fn(async () => ({ok: true, status: 200,
            json: async () => ({players: [{username: 'magnus', online: true, blitz_rating: 2800, rapid_rating: 2800}]})} as Response));
        vi.stubGlobal('fetch', fetchMock);
        render(routes(<PlayerSearch/>));
        fireEvent.click(screen.getByTestId('player-search-toggle'));
        fireEvent.change(screen.getByTestId('player-search-input'), {target: {value: 'm'}});
        await act(async () => {
            vi.advanceTimersByTime(300);
        });
        expect(fetchMock).not.toHaveBeenCalled();
        fireEvent.change(screen.getByTestId('player-search-input'), {target: {value: 'ma'}});
        await act(async () => {
            vi.advanceTimersByTime(300);
        });
        expect(String((fetchMock.mock.calls[0] as unknown as [string])[0])).toContain('/social/search?q=ma');
        fireEvent.click(await screen.findByText('magnus'));
        expect(screen.getByTestId('probe')).toHaveTextContent('/profile/magnus');
    });
});

describe('another player\'s profile', () => {
    it('following toggles, "Challenge" sends to the main board with the name', async () => {
        const relation = {username: 'magnus', self: false, following: false, followed_by: true, friends: false, online: true};
        const presence = {players: {magnus: {status: 'online', game_id: null}}};   // the status dot (task 44.1)
        vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => ({ok: true, status: 200,
            json: async () => (String(url).includes('/social/presence') ? presence
                : init?.method === 'POST' ? {...relation, following: true, friends: true} : relation)} as Response)));
        render(routes(<ProfileSocial username="magnus"/>));
        expect(await screen.findByText('online')).toBeInTheDocument();
        await act(async () => fireEvent.click(screen.getByTestId('profile-follow')));
        expect(screen.getByTestId('profile-friends')).toHaveTextContent('You are friends');
        fireEvent.click(screen.getByTestId('profile-challenge'));
        expect(screen.getByTestId('probe')).toHaveTextContent('/{"challenge":"magnus"}');
    });

    it('blocking from the profile asks first, then shows "Unblock"; unblocking needs no question (46.8)', async () => {
        let blocked = false;
        const relation = () => ({username: 'magnus', self: false, following: false, followed_by: false, friends: false,
            online: false, blocked});
        const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
            if (String(url).includes('/messages/block/')) blocked = init?.method === 'POST';
            return {ok: true, status: 200, json: async () => (String(url).includes('/social/presence') ? {players: {}}
                : String(url).includes('/messages/block/') ? {dm_policy: 'all', blocked: []} : relation())} as Response;
        });
        vi.stubGlobal('fetch', fetchMock);
        const ask = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
        render(routes(<ProfileSocial username="magnus"/>));
        const button = await screen.findByTestId('profile-block');
        expect(button).toHaveTextContent('Block');
        await act(async () => fireEvent.click(button));                     // declined: nothing is sent
        expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/messages/block/'))).toBe(false);
        await act(async () => fireEvent.click(button));                     // confirmed
        expect(await screen.findByText('Unblock')).toBeInTheDocument();
        await act(async () => fireEvent.click(screen.getByTestId('profile-block')));
        expect(await screen.findByText('Block')).toBeInTheDocument();
        expect(ask).toHaveBeenCalledTimes(2);                               // only the block asked
        ask.mockRestore();
    });

    it('a child sees "Block" on a profile, but not "Message" (owner decision 15.12, Q-1)', async () => {
        setKidModeOn(true);
        try {
            vi.stubGlobal('fetch', vi.fn(async (url: string) => ({ok: true, status: 200,
                json: async () => (String(url).includes('/social/presence') ? {players: {}}
                    : {username: 'magnus', self: false, following: false, followed_by: false, friends: false,
                        online: false, blocked: false})} as Response)));
            render(routes(<ProfileSocial username="magnus"/>));
            expect(await screen.findByTestId('profile-block')).toHaveTextContent('Block');
            expect(screen.queryByTestId('profile-message')).toBeNull();
        } finally {
            setKidModeOn(false);
        }
    });

    it('your own profile — there is no block', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200,
            json: async () => ({username: 'me', self: true, following: false, followed_by: false, friends: false, online: true})} as Response)));
        render(routes(<ProfileSocial username="me"/>));
        await act(async () => undefined);
        expect(screen.queryByTestId('profile-social')).toBeNull();
    });
});
