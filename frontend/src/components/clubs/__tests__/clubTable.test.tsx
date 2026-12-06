// The club table for the club's own website (task 41.34): the coach makes a key (shown once), sees the address and how
// many children are allowed, asks the guardians; the guardian's page consents only on the button, never on opening.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {ClubTableSection} from '../ClubTableSection';
import {ClubTableConsentPage} from '../ClubTableConsentPage';
import {setToken} from '../../../services/authToken';

const STATUS = {allowed: ['young_one'], key_set: false, key_created_at: null, students: 4, kids: 2, kids_allowed: 1,
    kids_without_email: 0};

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

beforeEach(() => setToken('jwt'));
afterEach(() => vi.unstubAllGlobals());

describe('club table section (coach)', () => {
    it('shows the address, makes a key shown once, and asks the guardians', async () => {
        let status = {...STATUS};
        const calls = stub((url, method) => {
            if (url.endsWith('/clubs/7/table/key') && method === 'POST') {
                status = {...status, key_set: true};
                return {body: {key: 'rct_secret', created_at: '2026-12-06T20:00:00Z'}};
            }
            if (url.endsWith('/clubs/7/table/consents')) return {body: {asked: 1, pending: 0, no_email: 0, undeliverable: 0, limited: 0}};
            if (url.endsWith('/clubs/7/table/consents/young_one') && method === 'DELETE') {
                status = {...status, allowed: [], kids_allowed: 0};
                return {status: 204, body: null};
            }
            return {body: status};
        });
        render(<MemoryRouter><ClubTableSection clubId={7}/></MemoryRouter>);
        expect(await screen.findByTestId('club-table-url')).toHaveTextContent('/api/v1/public/clubs/7/table');
        expect(screen.getByTestId('club-table-key-state')).toHaveTextContent('No key yet');
        expect(screen.getByTestId('club-table-kids')).toHaveTextContent('1 of 2');

        await act(async () => {
            fireEvent.click(screen.getByTestId('club-table-make-key'));
        });
        expect(await screen.findByTestId('club-table-new-key')).toHaveTextContent('rct_secret');
        expect(screen.getByTestId('club-table-key-state')).toHaveTextContent('A key is set');

        await act(async () => {
            fireEvent.click(screen.getByTestId('club-table-ask'));
        });
        expect(await screen.findByTestId('club-table-asked')).toHaveTextContent('Letters sent: 1');
        expect(calls.some((c) => c.url.endsWith('/clubs/7/table/consents') && c.method === 'POST')).toBe(true);

        // The coach takes a child out of the table (at the guardian's request).
        expect(screen.getByTestId('club-table-allowed')).toHaveTextContent('young_one');
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: 'Take young_one out of the table'}));
        });
        expect(screen.queryByTestId('club-table-allowed')).toBeNull();
        expect(screen.getByTestId('club-table-kids')).toHaveTextContent('0 of 2');
    });
});

describe('club table consent page (guardian)', () => {
    it('sends nothing on opening and consents on the button', async () => {
        const calls = stub(() => ({body: {club: 'AIK juniors', username: 'young_one'}}));
        render(
            <MemoryRouter initialEntries={['/clubs/table-consent?token=abcdefghijkl']}>
                <Routes><Route path="/clubs/table-consent" element={<ClubTableConsentPage/>}/></Routes>
            </MemoryRouter>,
        );
        expect(calls).toHaveLength(0);   // a mail scanner opening the link must not consent
        await act(async () => {
            fireEvent.click(screen.getByTestId('club-table-consent-agree'));
        });
        expect(await screen.findByTestId('club-table-consent-done')).toHaveTextContent('young_one');
        expect(calls[0]).toMatchObject({method: 'POST', body: {token: 'abcdefghijkl'}});
        expect(calls[0].url).toContain('/clubs/table-consent-confirm');
    });
});
