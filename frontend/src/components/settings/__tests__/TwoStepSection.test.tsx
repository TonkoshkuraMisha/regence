// Two-step sign-in in the settings (task 35.13): turning it on (secret, link, a confirming code, the recovery codes shown
// once), the moderator's note that the role requires it, and turning it off with the password and a code.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {TwoStepSection} from '../TwoStepSection';
import {getToken, setToken} from '../../../services/authToken';
import {gameSocket} from '../../../services/gameSocket';

const ok = (body: unknown, status = 200) => ({ok: true, status, json: async () => body}) as Response;

afterEach(() => {
    vi.unstubAllGlobals();
    setToken(null);
});

describe('TwoStepSection', () => {
    it('turns two-step sign-in on and shows the recovery codes once', async () => {
        setToken('jwt');
        const onTokenChange = vi.fn();
        let enabled = false;
        const calls: string[] = [];
        vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
            const path = String(url).replace(/^.*\/api\/v1/, '');
            calls.push(`${init?.method ?? 'GET'} ${path} ${init?.body ?? ''}`);
            if (path === '/auth/2fa/setup') return ok({secret: 'ABCDEF', otpauth_uri: 'otpauth://totp/Regence:me?secret=ABCDEF'});
            if (path === '/auth/2fa/enable') {
                enabled = true;
                return ok({recovery_codes: ['aaaaa-bbbbb', 'ccccc-ddddd'], access_token: 'jwt-after-2fa'});
            }
            return ok({enabled, required: true, recovery_left: enabled ? 2 : 0});
        }));
        await act(async () => {
            render(<TwoStepSection sectionClass="" headingClass="" onTokenChange={onTokenChange} username="alice"/>);
        });
        expect(screen.getByTestId('two-step-required')).toBeInTheDocument();

        expect(screen.getByTestId('two-step-begin')).toBeDisabled();  // the password first (task 39.8)
        fireEvent.change(screen.getByTestId('two-step-begin-password'), {target: {value: 'my-password'}});
        await act(async () => {
            fireEvent.click(screen.getByTestId('two-step-begin'));
        });
        expect(calls.some((c) => c.startsWith('POST /auth/2fa/setup') && c.includes('my-password'))).toBe(true);
        expect(screen.getByTestId('two-step-secret')).toHaveTextContent('ABCDEF');
        expect(screen.getByTestId('two-step-link')).toHaveAttribute('href', 'otpauth://totp/Regence:me?secret=ABCDEF');

        fireEvent.change(screen.getByTestId('two-step-code'), {target: {value: '123456'}});
        await act(async () => {
            fireEvent.click(screen.getByTestId('two-step-confirm'));
        });
        expect(calls.some((c) => c.startsWith('POST /auth/2fa/enable') && c.includes('123456'))).toBe(true);
        expect(screen.getByTestId('two-step-recovery')).toHaveTextContent('aaaaa-bbbbb');
        expect(screen.getByTestId('two-step-on')).toHaveTextContent('Recovery codes left: 2');
        // Task 39.4: the earlier sessions are revoked, this page goes on with the new token.
        expect(onTokenChange).toHaveBeenCalledWith('jwt-after-2fa');
        expect(getToken()).toBe('jwt-after-2fa');
    });

    it('a refused code brings the closed game socket back (review of task 39.4)', async () => {
        setToken('jwt');
        const connect = vi.spyOn(gameSocket, 'connect').mockImplementation(() => undefined);
        const disconnect = vi.spyOn(gameSocket, 'disconnect').mockImplementation(() => undefined);
        vi.stubGlobal('fetch', vi.fn(async (url: string) => {
            const path = String(url).replace(/^.*\/api\/v1/, '');
            if (path === '/auth/2fa/setup') return ok({secret: 'ABCDEF', otpauth_uri: 'otpauth://totp/Regence:me?secret=ABCDEF'});
            if (path === '/auth/2fa/enable') {
                return {ok: false, status: 400, json: async () => ({detail: {code: 'two_factor_invalid', params: {}, message: 'x'}})} as Response;
            }
            return ok({enabled: false, required: false, recovery_left: 0});
        }));
        await act(async () => {
            render(<TwoStepSection sectionClass="" headingClass="" onTokenChange={vi.fn()} username="alice"/>);
        });
        fireEvent.change(screen.getByTestId('two-step-begin-password'), {target: {value: 'my-password'}});  // task 39.8
        await act(async () => {
            fireEvent.click(screen.getByTestId('two-step-begin'));
        });
        fireEvent.change(screen.getByTestId('two-step-code'), {target: {value: '000000'}});
        await act(async () => {
            fireEvent.click(screen.getByTestId('two-step-confirm'));
        });
        expect(disconnect).toHaveBeenCalled();
        expect(connect).toHaveBeenCalledWith('jwt');
        connect.mockRestore();
        disconnect.mockRestore();
    });

    it('an enable answer without a token — the error; no undefined token is stored (task 48.16)', async () => {
        setToken('jwt');
        const onTokenChange = vi.fn();
        const connect = vi.spyOn(gameSocket, 'connect').mockImplementation(() => undefined);
        const disconnect = vi.spyOn(gameSocket, 'disconnect').mockImplementation(() => undefined);
        vi.stubGlobal('fetch', vi.fn(async (url: string) => {
            const path = String(url).replace(/^.*\/api\/v1/, '');
            if (path === '/auth/2fa/setup') return ok({secret: 'ABCDEF', otpauth_uri: 'otpauth://totp/Regence:me?secret=ABCDEF'});
            if (path === '/auth/2fa/enable') return ok({recovery_codes: ['aaaaa-bbbbb']});
            return ok({enabled: false, required: false, recovery_left: 0});
        }));
        await act(async () => {
            render(<TwoStepSection sectionClass="" headingClass="" onTokenChange={onTokenChange} username="alice"/>);
        });
        fireEvent.change(screen.getByTestId('two-step-begin-password'), {target: {value: 'my-password'}});
        await act(async () => {
            fireEvent.click(screen.getByTestId('two-step-begin'));
        });
        fireEvent.change(screen.getByTestId('two-step-code'), {target: {value: '123456'}});
        await act(async () => {
            fireEvent.click(screen.getByTestId('two-step-confirm'));
        });
        expect(screen.getByRole('alert')).toHaveTextContent('The server sent an unexpected answer');
        expect(onTokenChange).not.toHaveBeenCalled();
        expect(getToken()).toBe('jwt');
        expect(screen.queryByTestId('two-step-recovery')).not.toBeInTheDocument();
        expect(connect).toHaveBeenCalledWith('jwt');  // the socket comes back, as after any refusal
        connect.mockRestore();
        disconnect.mockRestore();
    });

    it('turns it off with the password and a code', async () => {
        setToken('jwt');
        const onTokenChange = vi.fn();
        const calls: string[] = [];
        vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
            const path = String(url).replace(/^.*\/api\/v1/, '');
            calls.push(`${init?.method ?? 'GET'} ${path} ${init?.body ?? ''}`);
            if (path === '/auth/2fa/disable') return ok({}, 204);
            return ok({enabled: calls.length < 2, required: false, recovery_left: 8});
        }));
        await act(async () => {
            render(<TwoStepSection sectionClass="" headingClass="" onTokenChange={onTokenChange} username="alice"/>);
        });
        fireEvent.change(screen.getByTestId('two-step-password'), {target: {value: 'pw'}});
        fireEvent.change(screen.getByTestId('two-step-off-code'), {target: {value: 'aaaaa-bbbbb'}});
        await act(async () => {
            fireEvent.click(screen.getByTestId('two-step-off'));
        });
        expect(calls.some((c) => c.startsWith('POST /auth/2fa/disable') && c.includes('"password":"pw"'))).toBe(true);
        expect(screen.getByTestId('two-step-begin')).toBeInTheDocument();
    });
});
