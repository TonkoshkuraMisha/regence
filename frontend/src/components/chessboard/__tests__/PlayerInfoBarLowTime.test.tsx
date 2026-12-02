// The visible low-time warning (task 36.9): at LOW_TIME_MS or less the clock turns red with an alarm sign named for
// screen readers (not colour alone), and pulses only while it runs; an empty clock (the game is over) is no warning.

import {render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {describe, expect, it} from 'vitest';
import {PlayerInfoBar} from '../PlayerInfoBar';
import {isLowTime, LOW_TIME_MS} from '../hooks/useClock';

function renderClock(timeMs: number, running: boolean) {
    return render(
        <MemoryRouter>
            <PlayerInfoBar boardWidthPx={480} isResizing={false} botProfile={null} isWhiteSide idleLabel="White"
                           showGameInfo playerInfo={{username: 'p', rating: '1500'}} hasRatingInfo={false}
                           capturedSymbols={[]} advantage={0} timeMs={timeMs} running={running}/>
        </MemoryRouter>,
    );
}

describe('low time', () => {
    it('the rule: up to LOW_TIME_MS, but not an empty clock', () => {
        expect(isLowTime(LOW_TIME_MS)).toBe(true);
        expect(isLowTime(LOW_TIME_MS + 1)).toBe(false);
        expect(isLowTime(0)).toBe(false);
    });

    it('a running low clock is red, named and pulsing; a stopped one does not pulse', () => {
        const {unmount} = renderClock(9000, true);
        const clock = screen.getByTestId('player-clock');
        expect(clock).toHaveAttribute('data-low-time', 'true');
        expect(screen.getByLabelText('Low time')).toBeInTheDocument();
        expect(clock.className).toContain('motion-safe:animate-pulse');
        unmount();
        renderClock(9000, false);
        expect(screen.getByTestId('player-clock').className).not.toContain('animate-pulse');
    });

    it('plenty of time: no warning', () => {
        renderClock(60000, true);
        expect(screen.getByTestId('player-clock')).not.toHaveAttribute('data-low-time');
        expect(screen.queryByLabelText('Low time')).not.toBeInTheDocument();
    });
});
