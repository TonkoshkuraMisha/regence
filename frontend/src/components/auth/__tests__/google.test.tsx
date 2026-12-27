// Sign-in with Google on the client (task 23.4): the sign-in window shows "Continue with Google" only where it is set up
// and leads to the server's start with the current page; the sign-up window suggests the Google name, sends the name with
// the same consent fields as a password registration and signs in; the settings section unlinks Google and shows the
// server's refusal.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import AuthModal from '../../AuthModal';
import {GoogleSignupModal} from '../GoogleSignupModal';
import {SignInMethodsSection} from '../../settings/SignInMethodsSection';
import {getToken, setToken} from '../../../services/authToken';

vi.mock('../../../services/beta', async (original) => ({
    ...(await original<typeof import('../../../services/beta')>()),
    useLoadedSiteConfig: () => ({inviteOnly: false, communityUrl: null, version: null, googleSignIn: true}),
}));

type Call = { url: string; method: string; body: unknown };

function stub(respond: (url: string, method: string) => { status?: number; body: unknown }) {
    const calls: Call[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        calls.push({url, method, body: init?.body ? JSON.parse(String(init.body)) : null});
        const {status = 200, body} = respond(url, method);
        return {ok: status < 400, status, json: async () => body} as Response;
    }));
    return calls;
}

afterEach(() => {
    vi.unstubAllGlobals();
    setToken(null);
});

describe('AuthModal and Google', () => {
    it('hides the button where Google is not set up', () => {
        render(<AuthModal onSuccess={() => undefined}/>);
        expect(screen.queryByTestId('auth-google')).not.toBeInTheDocument();
    });

    it('leads to the server start with the current page', () => {
        window.history.pushState({}, '', '/clubs?tab=1');
        render(<AuthModal onSuccess={() => undefined} googleSignIn/>);
        const link = screen.getByTestId('auth-google');
        expect(link.getAttribute('href')).toMatch(/\/api\/v1\/auth\/oauth\/google\/start\?next=%2Fclubs%3Ftab%3D1$/);
    });

    it('shows the refusal the callback returned with', () => {
        render(<AuthModal onSuccess={() => undefined} notice={{text: 'Sign-in with Google was cancelled'}}/>);
        expect(screen.getByText('Sign-in with Google was cancelled')).toBeInTheDocument();
    });
});

describe('GoogleSignupModal', () => {
    it('suggests the Google name, sends the consent and signs in', async () => {
        const calls = stub((_url, method) => (method === 'POST'
            ? {body: {access_token: 'jwt-google', next: '/puzzles'}}
            : {body: {username: 'Ann', email: 'ann@example.org'}}));
        const onDone = vi.fn();
        render(<GoogleSignupModal token="tok-123" inviteOnly={false} onDone={onDone} onClose={() => undefined}/>);
        expect(await screen.findByDisplayValue('Ann')).toBeInTheDocument();
        expect(screen.getByTestId('google-signup')).toHaveTextContent('ann@example.org');
        fireEvent.change(screen.getByTestId('google-username'), {target: {value: 'annie'}});
        fireEvent.click(screen.getByTestId('auth-age-adult'));
        fireEvent.click(screen.getByTestId('auth-terms'));
        await act(async () => {
            fireEvent.click(screen.getByTestId('google-signup-submit'));
        });
        const post = calls.find((c) => c.method === 'POST');
        expect(post?.url).toMatch(/\/auth\/oauth\/google\/signup$/);
        expect(post?.body).toEqual({token: 'tok-123', username: 'annie', accept_terms: true});
        expect(onDone).toHaveBeenCalledWith('jwt-google', '/puzzles');
        expect(getToken()).toBe('jwt-google');
    });

    it('a sign-up answer without a token - the unexpected-answer message, nothing is stored (task 48.16)', async () => {
        stub((_url, method) => (method === 'POST'
            ? {body: {next: '/puzzles'}}
            : {body: {username: 'Ann', email: null}}));
        const onDone = vi.fn();
        render(<GoogleSignupModal token="tok-123" inviteOnly={false} onDone={onDone} onClose={() => undefined}/>);
        expect(await screen.findByDisplayValue('Ann')).toBeInTheDocument();
        fireEvent.click(screen.getByTestId('auth-age-adult'));
        fireEvent.click(screen.getByTestId('auth-terms'));
        await act(async () => {
            fireEvent.click(screen.getByTestId('google-signup-submit'));
        });
        expect(screen.getByRole('alert')).toHaveTextContent('The server sent an unexpected answer');
        expect(onDone).not.toHaveBeenCalled();
        expect(getToken()).toBeNull();
    });
});

describe('SignInMethodsSection', () => {
    it('unlinks Google and shows the server refusal', async () => {
        setToken('jwt');
        stub((_url, method) => (method === 'DELETE'
            ? {status: 409, body: {detail: {code: 'oauth_last_method', params: {provider: 'Google'}, message: ''}}}
            : {body: {identities: [{provider: 'google', created_at: null}], google: true}}));
        render(<SignInMethodsSection sectionClass="" headingClass="" inputClass="" guardianCodeSet={false} username="player1"/>);
        expect(await screen.findByTestId('settings-signin-state')).toHaveTextContent('This account signs in with Google.');
        await act(async () => {
            fireEvent.click(screen.getByTestId('settings-signin-unlink'));
        });
        expect(await screen.findByRole('alert')).toHaveTextContent('Add an e-mail first');
    });

    it('a broken identities answer hides the section, as any failure does (task 48.16)', async () => {
        setToken('jwt');
        const calls = stub(() => ({body: {identities: [{provider: 'google'}], google: 'yes'}}));
        render(<SignInMethodsSection sectionClass="" headingClass="" inputClass="" guardianCodeSet={false} username="player1"/>);
        await vi.waitFor(() => expect(calls).toHaveLength(1));
        await act(async () => undefined);
        expect(screen.queryByTestId('settings-signin-state')).not.toBeInTheDocument();
    });
});
