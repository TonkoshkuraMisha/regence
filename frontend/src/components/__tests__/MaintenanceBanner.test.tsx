// The announced-maintenance banner (task 41.10): shown with the time while maintenance is ahead, gone once it passes,
// nothing when none is announced.

import {act, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {MaintenanceBanner} from '../MaintenanceBanner';

const ok = (body: unknown) => ({ok: true, status: 200, json: async () => body}) as Response;

afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
});

describe('MaintenanceBanner', () => {
    it('shows the announced time and disappears when it passes', async () => {
        vi.useFakeTimers({shouldAdvanceTime: true});
        const at = new Date(Date.now() + 60_000).toISOString();
        vi.stubGlobal('fetch', vi.fn(async () => ok({maintenance_at: at})));
        await act(async () => {
            render(<MaintenanceBanner/>);
        });
        expect(await screen.findByTestId('maintenance-banner')).toHaveTextContent('Short maintenance');
        await act(async () => {
            vi.advanceTimersByTime(61_000);
        });
        expect(screen.queryByTestId('maintenance-banner')).toBeNull();
    });

    it('shows nothing when no maintenance is announced', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ok({maintenance_at: null})));
        await act(async () => {
            render(<MaintenanceBanner/>);
        });
        expect(screen.queryByTestId('maintenance-banner')).toBeNull();
    });
});
