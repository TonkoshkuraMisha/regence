// A provisional rating in the game (task 46.6): the player bar shows "?" after it with the same explanation as the header,
// and the number itself stays a number (GameControlsPanel reads it with Number()).

import {render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {describe, expect, it} from 'vitest';
import {PlayerInfoBar} from '../PlayerInfoBar';
import type {GamePlayer} from '../types';

function renderBar(playerInfo: GamePlayer) {
    return render(
        <MemoryRouter>
            <PlayerInfoBar boardWidthPx={480} isResizing={false} botProfile={null} isWhiteSide idleLabel="White"
                           showGameInfo playerInfo={playerInfo} hasRatingInfo={false} capturedSymbols={[]}
                           advantage={0} timeMs={180000}/>
        </MemoryRouter>,
    );
}

describe('PlayerInfoBar provisional rating', () => {
    it('shows "?" and its explanation for a provisional rating only', () => {
        const {unmount} = renderBar({username: 'newcomer', rating: '1200', provisional: true});
        const badge = screen.getByTitle('Provisional rating: it settles after the first 30 games.');
        expect(badge.textContent).toBe('1200?');
        unmount();
        renderBar({username: 'regular', rating: '1500'});
        expect(screen.getByText('1500')).not.toHaveAttribute('title');
        expect(screen.queryByText('1500?')).toBeNull();
    });
});
