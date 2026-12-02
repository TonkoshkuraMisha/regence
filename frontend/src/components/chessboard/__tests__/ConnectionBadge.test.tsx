// The connection badge over the board (task 36.7): hidden while the connection is fine or no game is on the board;
// during a game it says "reconnecting" or "no network" in a polite live region.

import {act, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {ConnectionBadge} from '../ConnectionBadge';
import {gameSocket} from '../../../services/gameSocket';
import {CONNECTION_STATE_EVENT} from '../../../services/connectionState';

type Listener = (data: { state: string }) => void;

function fakeSocket() {
    let listener: Listener | null = null;
    vi.spyOn(gameSocket, 'on').mockImplementation((event: string, cb: Listener) => {
        if (event === CONNECTION_STATE_EVENT) listener = cb;
    });
    vi.spyOn(gameSocket, 'off').mockImplementation(() => undefined);
    return (state: string) => act(() => listener?.({state}));
}

describe('ConnectionBadge', () => {
    afterEach(() => vi.restoreAllMocks());

    it('says nothing while the connection is fine; during a game it tells reconnecting, then no network', () => {
        const change = fakeSocket();
        render(<ConnectionBadge active/>);
        const region = screen.getByTestId('connection-badge');
        expect(region).toHaveAttribute('aria-live', 'polite');
        expect(region).toBeEmptyDOMElement();
        change('reconnecting');
        expect(region).toHaveTextContent('Connection lost — reconnecting…');
        change('offline');
        expect(region).toHaveTextContent('No network — your moves will be sent when it is back');
        change('online');
        expect(region).toBeEmptyDOMElement();
    });

    it('stays hidden when no game is on the board', () => {
        const change = fakeSocket();
        render(<ConnectionBadge active={false}/>);
        change('reconnecting');
        expect(screen.getByTestId('connection-badge')).toBeEmptyDOMElement();
    });
});
