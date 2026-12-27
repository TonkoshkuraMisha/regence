// Sign-in with Lichess on the client (task 55.2): the sign-in window shows "Continue with Lichess" only where it is
// switched on and leads to the server's start; the settings link Lichess (the server's consent address, then a full-page
// navigation) and unlink it with the server's refusal naming Lichess; the sign-up window completes a Lichess sign-up on
// Lichess's route; a callback's refusal names the provider; the link route's 401 is an expired token, the flow's is not.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import AuthModal from '../../AuthModal';
import {GoogleSignupModal} from '../GoogleSignupModal';
import {SignInMethodsSection} from '../../settings/SignInMethodsSection';
import {setToken} from '../../../services/authToken';
import {isSignInPath} from '../../../services/http';
import {serverErrorMessage} from '../../../services/apiErrors';
import {PROVIDER_NAMES, parseProvider} from '../../../services/oauth';
import {makeI18n, renderUiMessage} from '../../../i18n';

vi.mock('../../../services/beta', async (original) => ({
    ...(await original<typeof import('../../../services/beta')>()),
    useLoadedSiteConfig: () => ({inviteOnly: false, communityUrl: null, version: null, googleSignIn: false, lichessSignIn: true}),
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

describe('AuthModal and Lichess', () => {
    it('hides the button where Lichess is off', () => {
        render(<AuthModal onSuccess={() => undefined}/>);
        expect(screen.queryByTestId('auth-lichess')).not.toBeInTheDocument();
    });

    it('leads to the server start with the current page', () => {
        window.history.pushState({}, '', '/puzzles?theme=fork');
        render(<AuthModal onSuccess={() => undefined} lichessSignIn/>);
        const link = screen.getByTestId('auth-lichess');
        expect(link).toHaveTextContent('Continue with Lichess');
        expect(link.getAttribute('href')).toMatch(/\/api\/v1\/auth\/oauth\/lichess\/start\?next=%2Fpuzzles%3Ftheme%3Dfork$/);
    });
});

describe('SignInMethodsSection and Lichess', () => {
    it('links Lichess: the password first, then the consent address, and goes there', async () => {
        setToken('jwt');
        const assign = vi.fn();
        vi.stubGlobal('location', {...window.location, pathname: '/settings', assign});
        const calls = stub((url) => (url.includes('/lichess/link')
            ? {body: {url: 'https://lichess.org/oauth?state=s'}}
            : {body: {identities: [], google: false, lichess: true}}));
        render(<SignInMethodsSection sectionClass="" headingClass="" inputClass="" guardianCodeSet={false} username="player1"/>);
        expect(await screen.findByTestId('settings-lichess-state')).toHaveTextContent('Link your Lichess account');
        fireEvent.click(screen.getByTestId('settings-lichess-link'));
        // A session alone does not link: nothing is asked before the password.
        expect(calls.some((call) => call.url.includes('/auth/oauth/lichess/link'))).toBe(false);
        expect(screen.getByTestId('settings-lichess-confirm')).toBeDisabled();
        fireEvent.change(screen.getByTestId('settings-lichess-secret'), {target: {value: 'my-password'}});
        await act(async () => {
            fireEvent.click(screen.getByTestId('settings-lichess-confirm'));
        });
        const link = calls.find((call) => call.url.includes('/auth/oauth/lichess/link'));
        expect(link?.method).toBe('POST');
        expect(link?.body).toEqual({password: 'my-password'});
        expect(link?.url).toContain('next=%2Fsettings');
        expect(assign).toHaveBeenCalledWith('https://lichess.org/oauth?state=s');
    });

    it('on a child\'s account the guardian code proves the owner', async () => {
        setToken('jwt');
        vi.stubGlobal('location', {...window.location, pathname: '/settings', assign: vi.fn()});
        const calls = stub((url) => (url.includes('/lichess/link')
            ? {body: {url: 'https://lichess.org/oauth?state=s'}}
            : {body: {identities: [], google: false, lichess: true}}));
        render(<SignInMethodsSection sectionClass="" headingClass="" inputClass="" guardianCodeSet username="kid1"/>);
        fireEvent.click(await screen.findByTestId('settings-lichess-link'));
        const field = screen.getByTestId('settings-lichess-secret');
        expect(field).toHaveAttribute('placeholder', 'Guardian code');
        fireEvent.change(field, {target: {value: 'guardian-code-42'}});
        await act(async () => {
            fireEvent.click(screen.getByTestId('settings-lichess-confirm'));
        });
        expect(calls.find((call) => call.url.includes('/lichess/link'))?.body).toEqual({guardian_code: 'guardian-code-42'});
    });

    it('unlinks Lichess and shows the refusal naming Lichess', async () => {
        setToken('jwt');
        const calls = stub((_url, method) => (method === 'DELETE'
            ? {status: 409, body: {detail: {code: 'oauth_last_method', params: {provider: 'Lichess'}, message: ''}}}
            : {body: {identities: [{provider: 'lichess', created_at: null}], google: false, lichess: true}}));
        render(<SignInMethodsSection sectionClass="" headingClass="" inputClass="" guardianCodeSet={false} username="player1"/>);
        expect(await screen.findByTestId('settings-lichess-state')).toHaveTextContent('This account signs in with Lichess.');
        await act(async () => {
            fireEvent.click(screen.getByTestId('settings-lichess-unlink'));
        });
        expect(calls.some((call) => call.method === 'DELETE' && call.url.endsWith('/auth/oauth/identities/lichess'))).toBe(true);
        expect(await screen.findByRole('alert')).toHaveTextContent('after unlinking Lichess');
    });

    it('an answer from a server before Lichess (no flag) keeps the section hidden', async () => {
        setToken('jwt');
        const calls = stub(() => ({body: {identities: [], google: false}}));
        render(<SignInMethodsSection sectionClass="" headingClass="" inputClass="" guardianCodeSet={false} username="player1"/>);
        await vi.waitFor(() => expect(calls).toHaveLength(1));
        await act(async () => undefined);
        expect(screen.queryByTestId('settings-lichess-state')).not.toBeInTheDocument();
    });
});

describe('the Lichess sign-up', () => {
    it('reads and completes the sign-up on the Lichess route', async () => {
        const calls = stub((_url, method) => (method === 'POST'
            ? {body: {access_token: 'new-jwt', token_type: 'bearer', next: '/'}}
            : {body: {username: 'knightrider', email: null}}));
        const onDone = vi.fn();
        render(<GoogleSignupModal token={"t".repeat(20)} provider="lichess" inviteOnly={false} onDone={onDone} onClose={() => undefined}/>);
        expect(await screen.findByDisplayValue('knightrider')).toBeInTheDocument();
        expect(calls[0].url).toContain('/auth/oauth/lichess/signup/');
        expect(screen.getByTestId('signup-import-note')).toHaveTextContent('Your recent Lichess games will be imported');
        fireEvent.click(screen.getByTestId('auth-age-adult'));
        fireEvent.click(screen.getByTestId('auth-terms'));
        await act(async () => {
            fireEvent.click(screen.getByTestId('google-signup-submit'));
        });
        expect(calls.at(-1)?.url).toMatch(/\/auth\/oauth\/lichess\/signup$/);
        expect(onDone).toHaveBeenCalledWith('new-jwt', '/');
    });
});

describe('the callback return', () => {
    it('names the provider of a refusal; an address without one was Google', () => {
        expect(parseProvider('lichess')).toBe('lichess');
        expect(parseProvider(null)).toBe('google');
        expect(parseProvider('elsewhere')).toBe('google');
        const message = serverErrorMessage('oauth_cancelled', {provider: PROVIDER_NAMES.lichess});
        expect(message && renderUiMessage(message, makeI18n('en').t)).toBe('Sign-in with Lichess was cancelled');
    });

    it('a 401 of the link route is an expired token; the flow routes answer for themselves', () => {
        expect(isSignInPath('/auth/oauth/lichess/link?next=%2Fsettings')).toBe(false);
        expect(isSignInPath('/auth/oauth/lichess/signup')).toBe(true);
        expect(isSignInPath('/auth/oauth/lichess/signup/abc')).toBe(true);
        expect(isSignInPath('/auth/oauth/google/signup')).toBe(true);
        expect(isSignInPath('/auth/oauth/identities')).toBe(false);
    });
});
