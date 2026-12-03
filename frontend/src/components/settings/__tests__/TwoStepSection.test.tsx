// Two-step sign-in in the settings (task 35.13): turning it on (secret, link, a confirming code, the recovery codes shown
// once), the moderator's note that the role requires it, and turning it off with the password and a code.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {TwoStepSection} from '../TwoStepSection';
import {setToken} from '../../../services/authToken';

const ok = (body: unknown, status = 200) => ({ok: true, status, json: async () => body}) as Response;

afterEach(() => {
    vi.unstubAllGlobals();
    setToken(null);
});

describe('TwoStepSection', () => {
    it('turns two-step sign-in on and shows the recovery codes once', async () => {
        setToken('jwt');
        let enabled = false;
        const calls: string[] = [];
        vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
            const path = String(url).replace(/^.*\/api\/v1/, '');
            calls.push(`${init?.method ?? 'GET'} ${path} ${init?.body ?? ''}`);
            if (path === '/auth/2fa/setup') return ok({secret: 'ABCDEF', otpauth_uri: 'otpauth://totp/Regence:me?secret=ABCDEF'});
            if (path === '/auth/2fa/enable') {
                enabled = true;
                return ok({recovery_codes: ['aaaaa-bbbbb', 'ccccc-ddddd']});
            }
            return ok({enabled, required: true, recovery_left: enabled ? 2 : 0});
        }));
        await act(async () => {
            render(<TwoStepSection sectionClass="" headingClass=""/>);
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
    });

    it('turns it off with the password and a code', async () => {
        setToken('jwt');
        const calls: string[] = [];
        vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
            const path = String(url).replace(/^.*\/api\/v1/, '');
            calls.push(`${init?.method ?? 'GET'} ${path} ${init?.body ?? ''}`);
            if (path === '/auth/2fa/disable') return ok({}, 204);
            return ok({enabled: calls.length < 2, required: false, recovery_left: 8});
        }));
        await act(async () => {
            render(<TwoStepSection sectionClass="" headingClass=""/>);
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
