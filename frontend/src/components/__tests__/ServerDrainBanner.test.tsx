// The "server restarts soon" notice (task 35.10): shown on server_draining, gone on server_drain_ended or when the
// drain deadline passes.
import {act, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {ServerDrainBanner} from '../ServerDrainBanner';
import {gameSocket} from '../../services/gameSocket';

type Listener = (data: any) => void;
const listeners: Record<string, Listener[]> = {};

vi.mock('../../services/gameSocket', () => ({
    gameSocket: {
        on: vi.fn((event: string, cb: Listener) => { (listeners[event] ??= []).push(cb); }),
        off: vi.fn((event: string, cb: Listener) => { listeners[event] = (listeners[event] ?? []).filter((l) => l !== cb); }),
    },
}));

function emit(event: string, data: object = {}) {
    act(() => (listeners[event] ?? []).forEach((cb) => cb({event, ...data})));
}

describe('ServerDrainBanner', () => {
    afterEach(() => vi.useRealTimers());

    it('shows the notice during a drain and hides it when the drain ends', () => {
        render(<ServerDrainBanner/>);
        expect(screen.getByTestId('server-drain-banner').textContent).toBe('');
        emit('server_draining', {deadline_ms: Date.now() + 60_000});
        expect(screen.getByTestId('server-drain-banner').textContent).not.toBe('');
        emit('server_drain_ended');
        expect(screen.getByTestId('server-drain-banner').textContent).toBe('');
        expect(gameSocket.on).toHaveBeenCalledWith('server_draining', expect.any(Function));
    });

    it('hides the notice by itself when the drain deadline passes', () => {
        vi.useFakeTimers();
        render(<ServerDrainBanner/>);
        emit('server_draining', {deadline_ms: Date.now() + 5_000});
        expect(screen.getByTestId('server-drain-banner').textContent).not.toBe('');
        act(() => { vi.advanceTimersByTime(5_001); });
        expect(screen.getByTestId('server-drain-banner').textContent).toBe('');
    });
});
