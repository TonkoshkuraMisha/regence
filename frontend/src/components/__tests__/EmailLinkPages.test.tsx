// Pages of links from e-mails (task 17.5): e-mail confirmation, a new password and a new guardian code (task 41.11).

import {fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {GuardianCodePage, ResetPasswordPage, VerifyEmailPage} from '../EmailLinkPages';
import {getToken, setToken} from '../../services/authToken';

const response = (status: number, body: unknown = {}) => ({ok: status < 400, status, json: async () => body}) as Response;

afterEach(() => {
    vi.unstubAllGlobals();
    localStorage.clear();
});

describe('links from e-mails', () => {
    it('confirmation: the token from the address is sent once, the address is shown', async () => {
        const fetchMock = vi.fn(async () => response(200, {email: 'alice@example.com'}));
        vi.stubGlobal('fetch', fetchMock);
        render(<MemoryRouter initialEntries={['/verify-email?token=abcdefghijkl']}><VerifyEmailPage/></MemoryRouter>);
        expect(await screen.findByRole('status')).toHaveTextContent('The address alice@example.com is confirmed');
        expect(fetchMock).toHaveBeenCalledTimes(1);
        expect(JSON.parse(String((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].body)))
            .toEqual({token: 'abcdefghijkl'});
    });

    it('the token leaves the address once read and is still the one sent (task 43.15)', async () => {
        const fetchMock = vi.fn(async () => response(204));
        vi.stubGlobal('fetch', fetchMock);
        window.history.pushState(null, '', '/reset-password?token=abcdefghijkl&lang=uk');
        render(<MemoryRouter initialEntries={['/reset-password?token=abcdefghijkl&lang=uk']}><ResetPasswordPage/></MemoryRouter>);
        expect(window.location.search).toBe('?lang=uk');                 // no token in the history or a report's address
        fireEvent.change(screen.getByLabelText(/New password \(at least/), {target: {value: 'brand-new-pass'}});
        fireEvent.change(screen.getByLabelText('New password again'), {target: {value: 'brand-new-pass'}});
        fireEvent.click(screen.getByRole('button', {name: 'Save password'}));
        expect(await screen.findByRole('status')).toHaveTextContent('Password changed');
        expect(JSON.parse(String((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].body)).token).toBe('abcdefghijkl');
        window.history.pushState(null, '', '/');
    });

    it('a confirmation answer without the address — an error, not «undefined» (task 48.16)', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => response(200, {})));
        render(<MemoryRouter initialEntries={['/verify-email?token=abcdefghijkl']}><VerifyEmailPage/></MemoryRouter>);
        expect(await screen.findByRole('alert')).toHaveTextContent('The server sent an unexpected answer');
        expect(screen.queryByText(/undefined/)).not.toBeInTheDocument();
    });

    it('an outdated link — the server text', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => response(400, {detail: {code: 'email_link_invalid'}})));
        render(<MemoryRouter initialEntries={['/verify-email?token=abcdefghijkl']}><VerifyEmailPage/></MemoryRouter>);
        expect(await screen.findByRole('alert')).toHaveTextContent('The link is invalid');
    });

    it('new password: a check of length and match, then saving and logout', async () => {
        const fetchMock = vi.fn(async () => response(204));
        vi.stubGlobal('fetch', fetchMock);
        setToken('old');
        render(<MemoryRouter initialEntries={['/reset-password?token=abcdefghijkl']}><ResetPasswordPage/></MemoryRouter>);
        fireEvent.change(screen.getByLabelText(/New password \(at least/), {target: {value: 'short'}});
        fireEvent.click(screen.getByRole('button', {name: 'Save password'}));
        expect(screen.getByRole('alert')).toHaveTextContent('at least 8');
        fireEvent.change(screen.getByLabelText(/New password \(at least/), {target: {value: 'brand-new-pass'}});
        fireEvent.change(screen.getByLabelText('New password again'), {target: {value: 'brand-new-pass'}});
        fireEvent.click(screen.getByRole('button', {name: 'Save password'}));
        expect(await screen.findByRole('status')).toHaveTextContent('Password changed');
        expect(JSON.parse(String((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].body)))
            .toEqual({token: 'abcdefghijkl', new_password: 'brand-new-pass'});
        expect(getToken()).toBeNull();
    });

    it('new guardian code: nothing is sent until the button, the codes must match, kid mode stays on', async () => {
        const fetchMock = vi.fn(async () => response(200, {username: 'little_tal'}));
        vi.stubGlobal('fetch', fetchMock);
        setToken('child-session');
        render(<MemoryRouter initialEntries={['/guardian-code?token=abcdefghijkl']}><GuardianCodePage/></MemoryRouter>);
        expect(fetchMock).not.toHaveBeenCalled();  // a mail scanner opening the link changes nothing
        fireEvent.change(screen.getByLabelText(/New guardian code/), {target: {value: '9090'}});
        fireEvent.change(screen.getByLabelText('New code again'), {target: {value: '9091'}});
        fireEvent.click(screen.getByRole('button', {name: 'Save the code'}));
        expect(screen.getByRole('alert')).toHaveTextContent('The codes differ');
        expect(fetchMock).not.toHaveBeenCalled();
        fireEvent.change(screen.getByLabelText('New code again'), {target: {value: '9090'}});
        fireEvent.click(screen.getByRole('button', {name: 'Save the code'}));
        expect(await screen.findByRole('status')).toHaveTextContent('The new guardian code for little_tal is saved');
        expect(JSON.parse(String((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].body)))
            .toEqual({token: 'abcdefghijkl', new_code: '9090'});
        expect(getToken()).toBe('child-session');  // the child's session is not ended
    });
});
