// Game hall header (GameHallHeader): the session score appears only after the first finished game; sound and flip are
// icon buttons with accessible names.

import {fireEvent, render, screen} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {GameHallHeader} from '../GameHallHeader';

function setup(stats = {wins: 0, losses: 0, draws: 0}) {
    const handlers = {onToggleSound: vi.fn(), onFlipBoard: vi.fn()};
    render(<GameHallHeader sessionStats={stats} isSoundMuted={false} {...handlers}/>);
    return handlers;
}

describe('GameHallHeader', () => {
    it('no score before the first finished game', () => {
        setup();
        expect(screen.queryByTestId('session-score')).toBeNull();
    });

    it('after a game the score is shown', () => {
        setup({wins: 1, losses: 0, draws: 2});
        expect(screen.getByTestId('session-score')).toHaveTextContent('+1-0=2');
    });

    it('sound and flip are icon buttons with names', () => {
        const h = setup();
        fireEvent.click(screen.getByRole('button', {name: 'Flip the board'}));
        fireEvent.click(screen.getByRole('button', {name: /sound/i}));
        expect(h.onFlipBoard).toHaveBeenCalled();
        expect(h.onToggleSound).toHaveBeenCalled();
    });
});
