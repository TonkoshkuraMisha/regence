// A child joins a club with the guardian's consent (task 36.2b): the invite page says the letter went to the guardian
// (masked address) instead of opening the club, a request still waiting says so, and the guardian's link confirms.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {ClubJoinPage} from '../ClubJoinPage';
import {ClubGuardianPage} from '../ClubGuardianPage';
import {setToken} from '../../../services/authToken';
import {setKidModeOn} from '../../../services/kidMode';

const CARD = {id: 7, name: 'Kyiv juniors', about: '', coach: 'coach', students: 3, is_coach: false, listed: false};

function stub(respond: (url: string, method: string) => {status?: number; body: unknown}) {
    const calls: {url: string; method: string; body: unknown}[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        calls.push({url, method, body: init?.body ? JSON.parse(String(init.body)) : null});
        const {status = 200, body} = respond(url, method);
        return {ok: status < 400, status, json: async () => body} as Response;
    }));
    return calls;
}

function renderAt(path: string) {
    return render(
        <MemoryRouter initialEntries={[path]}>
            <Routes>
                <Route path="/clubs/join/:code" element={<ClubJoinPage/>}/>
                <Route path="/clubs/guardian" element={<ClubGuardianPage/>}/>
            </Routes>
        </MemoryRouter>,
    );
}

beforeEach(() => setToken('jwt'));
afterEach(() => {
    vi.unstubAllGlobals();
    setKidModeOn(false);
});

describe('club guardian consent', () => {
    it('a child is told the letter went to the guardian', async () => {
        stub((_url, method) => ({body: method === 'POST'
            ? {pending_guardian: true, club_id: 7, club: 'Kyiv juniors', email: 'pa***@example.org'}
            : {...CARD, joined: false, pending_guardian: false}}));
        renderAt('/clubs/join/ABCD2345');
        await screen.findByText('Kyiv juniors');
        await act(async () => {
            fireEvent.click(screen.getByTestId('club-join-confirm'));
        });
        expect(screen.getByTestId('club-guardian-sent')).toHaveTextContent('pa***@example.org');
    });

    it('a request still waiting says so instead of the join button', async () => {
        // A child's request: the page reads kid mode since task 39.173 (with it off, the player's own join brings it back).
        setKidModeOn(true);
        stub(() => ({body: {...CARD, joined: false, pending_guardian: true}}));
        renderAt('/clubs/join/ABCD2345');
        expect(await screen.findByTestId('club-guardian-waiting')).toBeInTheDocument();
        expect(screen.queryByTestId('club-join-confirm')).toBeNull();
    });

    it('opening the link sends nothing: a mail scanner or a link preview must not consent (task 39.16)', async () => {
        setToken(null);
        const calls = stub(() => ({body: {club: 'Kyiv juniors', username: 'kid'}}));
        await act(async () => {
            renderAt('/clubs/guardian?token=abcdefghijklmnop');
        });
        expect(screen.getByTestId('club-guardian-agree')).toBeInTheDocument();
        expect(calls).toEqual([]);
    });

    it('"I agree" confirms and names the child and the club', async () => {
        setToken(null);
        const calls = stub(() => ({body: {club: 'Kyiv juniors', username: 'kid'}}));
        await act(async () => {
            renderAt('/clubs/guardian?token=abcdefghijklmnop');
        });
        await act(async () => {
            fireEvent.click(screen.getByTestId('club-guardian-agree'));
        });
        expect(await screen.findByTestId('club-guardian-done')).toHaveTextContent('kid');
        expect(calls).toHaveLength(1);
        expect(calls[0].body).toEqual({token: 'abcdefghijklmnop'});
    });

    it('a used link shows the reason', async () => {
        setToken(null);
        stub(() => ({status: 400, body: {detail: {code: 'email_link_invalid', params: {}, message: 'x'}}}));
        await act(async () => {
            renderAt('/clubs/guardian?token=abcdefghijklmnop');
        });
        await act(async () => {
            fireEvent.click(screen.getByTestId('club-guardian-agree'));
        });
        expect(await screen.findByTestId('club-guardian-error')).toBeInTheDocument();
    });
});
