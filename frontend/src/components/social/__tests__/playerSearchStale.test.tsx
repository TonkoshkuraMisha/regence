// Player search keeps the answer of the latest query (task 45.10, finding E-12): a slow answer for "ma" arriving after
// the answer for "magnus" must not replace the list.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {PlayerSearch} from '../SocialHeader';
import {setToken} from '../../../services/authToken';

const card = (username: string) => ({username, avatar: null, rating: 1500, online: false});

beforeEach(() => {
    setToken('jwt');
    vi.useFakeTimers({shouldAdvanceTime: true});
});
afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
});

describe('PlayerSearch', () => {
    it('a slow answer for an older query does not replace the newer list', async () => {
        let answerShort: (body: unknown) => void = () => undefined;
        const slow = new Promise((resolve) => {
            answerShort = resolve;
        });
        vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request) => {
            const url = String(input);
            const body = url.includes('q=magnus') ? {players: [card('magnus')]} : slow;
            return {ok: true, status: 200, json: async () => body} as Response;
        }));
        render(<MemoryRouter><PlayerSearch/></MemoryRouter>);
        fireEvent.click(screen.getByTestId('player-search-toggle'));
        const input = screen.getByTestId('player-search-input');
        fireEvent.change(input, {target: {value: 'ma'}});
        await act(async () => {
            await vi.advanceTimersByTimeAsync(300);       // the request for "ma" leaves and hangs
        });
        fireEvent.change(input, {target: {value: 'magnus'}});
        await act(async () => {
            await vi.advanceTimersByTimeAsync(300);
        });
        expect(await screen.findByText('magnus')).toBeTruthy();
        await act(async () => {
            answerShort({players: [card('mark'), card('maria')]});
            await vi.advanceTimersByTimeAsync(50);
        });
        expect(screen.queryByText('mark')).toBeNull();
        expect(screen.getByText('magnus')).toBeTruthy();
    });
});
