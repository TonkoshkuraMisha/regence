// A small board (production 06.12.2026, 280 px): the name showed as "A. Hi…" / "Hun…". Below COMPACT_BAR_PX the rating
// moves to the second line and the clock narrows so the name gets the room. Since the owner's request of 08.12.2026 the
// name is never cut with "...": it is shown in full and wraps when it does not fit (no title needed).

import {render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {COMPACT_BAR_PX, PlayerInfoBar} from '../PlayerInfoBar';
import {NARROW_SIDE_COLUMN_QUERY} from '../boardUtils';

afterEach(() => vi.unstubAllGlobals());

/** A window where exactly the media queries in `matching` match. */
function windowMatching(...matching: string[]) {
    vi.stubGlobal('matchMedia', (query: string) => ({
        matches: matching.includes(query), media: query, addEventListener: () => {}, removeEventListener: () => {},
    }));
}

function renderBar(boardWidthPx: number | undefined) {
    return render(
        <MemoryRouter>
            <PlayerInfoBar boardWidthPx={boardWidthPx} isResizing={false} botProfile={null} isWhiteSide idleLabel="White"
                           showGameInfo playerInfo={{username: 'HungryLion84', rating: '1850'}} hasRatingInfo={false}
                           capturedSymbols={['♟']} advantage={0} timeMs={300000}/>
        </MemoryRouter>,
    );
}

describe('player bar on a small board', () => {
    it('compact: the rating is on the second line, the clock is narrow, the full name is shown and wraps', () => {
        renderBar(280);
        const name = screen.getByTestId('player-bar-name');
        expect(name).toHaveTextContent('HungryLion84');
        expect(name.className).toContain('wrap-anywhere');
        expect(name.className).not.toContain('truncate');
        const rating = screen.getByText('1850');
        expect(name.parentElement?.contains(rating)).toBe(false);   // not on the name's line
        expect(screen.getByTestId('player-clock').className).toContain('min-w-[84px]');
    });

    it(`from ${COMPACT_BAR_PX} px on, the rating stays next to the name and the clock keeps its width`, () => {
        renderBar(COMPACT_BAR_PX);
        const name = screen.getByTestId('player-bar-name');
        expect(name.parentElement?.contains(screen.getByText('1850'))).toBe(true);
        expect(screen.getByTestId('player-clock').className).toContain('min-w-[116px]');
    });
});

describe('player bar beside the board in the narrow side column (1280-1535 px, task 48.41)', () => {
    it('is compact there: a long name was broken over three lines in the 310 px column', () => {
        windowMatching(NARROW_SIDE_COLUMN_QUERY);
        renderBar(undefined);
        const name = screen.getByTestId('player-bar-name');
        expect(name.parentElement?.contains(screen.getByText('1850'))).toBe(false);
        expect(screen.getByTestId('player-clock').className).toContain('min-w-[84px]');
    });

    it('keeps its full size in the wider column from 1536 px', () => {
        windowMatching();
        renderBar(undefined);
        expect(screen.getByTestId('player-bar-name').parentElement?.contains(screen.getByText('1850'))).toBe(true);
        expect(screen.getByTestId('player-clock').className).toContain('min-w-[116px]');
    });
});
