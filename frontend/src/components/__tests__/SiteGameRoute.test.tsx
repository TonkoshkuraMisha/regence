// The site game route (task 35.14b): an old numeric link opens the game and the address bar switches to the random
// public id; the viewer always gets the numeric id it loads by.

import {render, screen, waitFor} from '@testing-library/react';
import {MemoryRouter, Route, Routes, useLocation} from 'react-router-dom';
import {afterEach, describe, expect, it, vi} from 'vitest';

vi.mock('../GameViewer', () => ({
    default: ({gameId}: { gameId?: string }) => <div data-testid="viewer">{gameId}</div>,
}));

import {SiteGameRoute} from '../SiteGameRoute';

function Address() {
    return <span data-testid="address">{useLocation().pathname}</span>;
}

afterEach(() => vi.unstubAllGlobals());

describe('SiteGameRoute', () => {
    it('opens an old numeric link and shows the public id in the address', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => ({id: 27616, public_id: 'k3vq8mx2rt'})}) as Response));
        render(
            <MemoryRouter initialEntries={['/game/27616']}>
                <Routes><Route path="/game/:gameId" element={<><SiteGameRoute/><Address/></>}/></Routes>
            </MemoryRouter>,
        );
        expect(await screen.findByTestId('viewer')).toHaveTextContent('27616');
        // The address switches after the lookup answers: waited for, not read at once (it raced under a loaded run).
        await waitFor(() => expect(screen.getByTestId('address')).toHaveTextContent('/game/k3vq8mx2rt'));
    });

    it('a game from before keeps its numeric address', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => ({id: 15, public_id: null})}) as Response));
        render(
            <MemoryRouter initialEntries={['/game/15']}>
                <Routes><Route path="/game/:gameId" element={<><SiteGameRoute/><Address/></>}/></Routes>
            </MemoryRouter>,
        );
        expect(await screen.findByTestId('viewer')).toHaveTextContent('15');
        expect(screen.getByTestId('address')).toHaveTextContent('/game/15');
    });
});
