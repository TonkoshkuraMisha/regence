// Supporting the project (task 25.4): the ways from the server (a platform link, a wallet with a copy button), "coming
// soon" without them, a claim from a signed-in player, a sign-in note for a guest, the thanks for a sponsor; the sponsor
// badge next to a name.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {SupportPage} from '../SupportPage';
import {SponsorBadge} from '../SponsorBadge';
import {clearToken, setToken} from '../../services/authToken';
import type {SupportInfo} from '../../services/support';

const INFO: SupportInfo = {
    methods: [
        {key: 'patreon', kind: 'patreon', url: 'https://www.patreon.com/regence'},
        {key: 'crypto:BTC', kind: 'crypto', network: 'BTC', address: 'bc1qexample'},
    ],
    sponsor: false,
    claims: [],
};

function stub(info: SupportInfo) {
    const calls: { url: string; method: string; body: unknown }[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        calls.push({url, method, body: init?.body ? JSON.parse(String(init.body)) : null});
        return {ok: true, status: method === 'POST' ? 201 : 200, json: async () => (method === 'POST' ? {id: 1} : info)} as Response;
    }));
    return calls;
}

const renderPage = () => render(<MemoryRouter><SupportPage/></MemoryRouter>);

afterEach(() => {
    vi.unstubAllGlobals();
    clearToken();
    localStorage.clear();
});

describe('SupportPage', () => {
    it('shows the ways and sends a claim with the chosen way and the reference', async () => {
        setToken('jwt');
        const calls = stub(INFO);
        renderPage();
        const methods = await screen.findByTestId('support-methods');
        expect(methods).toHaveTextContent('Patreon');
        expect(methods).toHaveTextContent('Crypto wallet (BTC)');
        expect(methods).toHaveTextContent('bc1qexample');
        expect(screen.getByRole('link', {name: 'Open'})).toHaveAttribute('href', 'https://www.patreon.com/regence');

        fireEvent.change(screen.getByTestId('support-method'), {target: {value: 'crypto:BTC'}});
        fireEvent.change(screen.getByTestId('support-reference'), {target: {value: ' tx123 '}});
        await act(async () => {
            fireEvent.click(screen.getByTestId('support-send'));
        });
        expect(calls.find((c) => c.method === 'POST')?.body).toEqual({method: 'crypto:BTC', reference: 'tx123'});
        expect(screen.getByRole('status')).toHaveTextContent('A moderator will check it soon');
    });

    it('without ways says they are coming; a guest is offered sign-in; a sponsor is thanked', async () => {
        stub({methods: [], sponsor: false, claims: []});
        const {unmount} = renderPage();
        expect(await screen.findByText('The ways to support will appear here soon.')).toBeInTheDocument();
        unmount();

        stub(INFO);
        const guest = renderPage();
        expect(await screen.findByTestId('guest-notice')).toBeInTheDocument();
        expect(screen.queryByTestId('support-claim')).not.toBeInTheDocument();
        guest.unmount();

        setToken('jwt');
        stub({...INFO, sponsor: true});
        renderPage();
        expect(await screen.findByTestId('support-thanks')).toHaveTextContent('Thank you for supporting Regence!');
    });
    it('a broken answer is an error line, not a crash (task 48.16)', async () => {
        setToken('jwt');
        stub({...INFO, methods: null} as unknown as SupportInfo);
        renderPage();
        expect(await screen.findByText(/unexpected answer/i)).toBeInTheDocument();
        expect(screen.queryByTestId('support-methods')).not.toBeInTheDocument();
    });
});

describe('SponsorBadge', () => {
    it('is the patron wreath linking to the support page for a sponsor and nothing otherwise', () => {
        const {rerender} = render(<MemoryRouter><SponsorBadge sponsor/></MemoryRouter>);
        expect(screen.getByTestId('sponsor-badge')).toHaveAttribute('href', '/support');
        expect(screen.getByTestId('sponsor-badge').querySelector('[data-glyph="sponsor-wreath"]')).not.toBeNull();
        expect(screen.getByLabelText('Patron of Regence: this player supports the project')).toBeInTheDocument();
        rerender(<MemoryRouter><SponsorBadge sponsor={false}/></MemoryRouter>);
        expect(screen.queryByTestId('sponsor-badge')).not.toBeInTheDocument();
    });
});
