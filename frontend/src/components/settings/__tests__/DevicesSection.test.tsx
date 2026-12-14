// Signed-in devices (task 36.12): the list names the browser and the system, marks this device, and signs another one
// out with DELETE /auth/sessions/<id>, then reloads the list.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {DevicesSection} from '../DevicesSection';
import {setToken} from '../../../services/authToken';

const DEVICES = [
    {id: 'a1', browser: 'chrome', system: 'windows', signed_in_at: 1764600000, last_used_at: 1764680000, current: true},
    {id: 'b2', browser: 'safari', system: 'ios', signed_in_at: 1764500000, last_used_at: 1764550000, current: false},
];

afterEach(() => {
    vi.unstubAllGlobals();
    setToken(null);
});

describe('DevicesSection', () => {
    it('lists the devices and signs another one out', async () => {
        setToken('jwt');
        const calls: string[] = [];
        let list = DEVICES;
        vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
            calls.push(`${init?.method ?? 'GET'} ${String(url)}`);
            if (init?.method === 'DELETE') {
                list = DEVICES.slice(0, 1);
                return {ok: true, status: 204, json: async () => ({})} as Response;
            }
            return {ok: true, status: 200, json: async () => ({sessions: list})} as Response;
        }));
        await act(async () => {
            render(<DevicesSection sectionClass="" headingClass=""/>);
        });
        const rows = screen.getAllByTestId('device-row');
        expect(rows[0]).toHaveTextContent('Chrome on Windows');
        expect(rows[0]).toHaveTextContent('this device');
        expect(rows[1]).toHaveTextContent('Safari on iOS');
        expect(screen.queryByTestId('device-sign-out-a1')).not.toBeInTheDocument();
        await act(async () => {
            fireEvent.click(screen.getByTestId('device-sign-out-b2'));
        });
        expect(calls.some((c) => /^DELETE .*\/auth\/sessions\/b2$/.test(c))).toBe(true);
        expect(screen.getAllByTestId('device-row')).toHaveLength(1);
    });

    it('a list with a broken device — an error line, no rows (task 48.16)', async () => {
        setToken('jwt');
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200,
            json: async () => ({sessions: [{...DEVICES[0], last_used_at: 'yesterday'}]})}) as Response));
        await act(async () => {
            render(<DevicesSection sectionClass="" headingClass=""/>);
        });
        expect(screen.getByRole('alert')).toHaveTextContent('The server sent an unexpected answer');
        expect(screen.queryByTestId('device-row')).not.toBeInTheDocument();
    });
});
