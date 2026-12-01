// The sponsor badge in the game (task 25.4): the player bar shows the patron's wreath next to a sponsor's name while a game is
// on, not as a link (a click must not take the player away from the board), and nothing for other players.

import {render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {describe, expect, it} from 'vitest';
import {PlayerInfoBar} from '../PlayerInfoBar';
import type {GamePlayer} from '../types';

function renderBar(playerInfo: GamePlayer, showGameInfo = true) {
    return render(
        <MemoryRouter>
            <PlayerInfoBar boardWidthPx={480} isResizing={false} botProfile={null} isWhiteSide idleLabel="White"
                           showGameInfo={showGameInfo} playerInfo={playerInfo} hasRatingInfo={false} capturedSymbols={[]}
                           advantage={0} timeMs={180000}/>
        </MemoryRouter>,
    );
}

describe('PlayerInfoBar sponsor badge', () => {
    it('shows the patron wreath, not a link, next to a sponsor in a game', () => {
        renderBar({username: 'patron', rating: '1500', sponsor: true});
        const badge = screen.getByTestId('sponsor-badge');
        expect(badge.tagName).toBe('SPAN');
        expect(badge).toHaveAttribute('aria-label', 'Patron of Regence: this player supports the project');
    });

    it('shows nothing for a player without the badge or before the game', () => {
        const {unmount} = renderBar({username: 'player', rating: '1500'});
        expect(screen.queryByTestId('sponsor-badge')).not.toBeInTheDocument();
        unmount();
        renderBar({username: 'patron', rating: '1500', sponsor: true}, false);
        expect(screen.queryByTestId('sponsor-badge')).not.toBeInTheDocument();
    });
});
