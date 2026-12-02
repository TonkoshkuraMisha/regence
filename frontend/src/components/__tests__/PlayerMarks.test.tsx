// The marks after a player's name (PlayerMarks.tsx, owner request 01.12.2026): today's best tournament place right after
// the name - a gold, silver or bronze cup - then the patron's wreath of a sponsor; nothing for a player without marks.

import {render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {describe, expect, it} from 'vitest';
import {PlayerMarks} from '../PlayerMarks';

const renderMarks = (props: Parameters<typeof PlayerMarks>[0]) =>
    render(<MemoryRouter><span>Player</span><PlayerMarks {...props}/></MemoryRouter>);

describe('PlayerMarks', () => {
    it('the cup of the best place comes first, the sponsor wreath after it', () => {
        renderMarks({sponsor: true, podium: 1});
        const row = screen.getByTestId('player-marks');
        const glyphs = Array.from(row.querySelectorAll('[data-glyph]')).map((el) => el.getAttribute('data-glyph'));
        expect(glyphs).toEqual(['podium-1', 'sponsor-wreath']);
        expect(screen.getByRole('img', {name: 'Today: first place in a tournament'})).toBeInTheDocument();
        expect(screen.getByTestId('sponsor-badge')).toHaveAttribute('href', '/support');
    });

    it.each([[2, 'Today: second place in a tournament'], [3, 'Today: third place in a tournament']])(
        'place %i is its own metal with its own tooltip', (place, label) => {
            renderMarks({podium: place});
            expect(screen.getByRole('img', {name: label}).querySelector(`[data-glyph="podium-${place}"]`)).not.toBeNull();
            expect(screen.queryByTestId('sponsor-badge')).not.toBeInTheDocument();
        });

    it('a player without marks gets no empty row; a place outside the podium is no cup', () => {
        renderMarks({sponsor: false, podium: null});
        expect(screen.queryByTestId('player-marks')).not.toBeInTheDocument();
        renderMarks({sponsor: true, podium: 4});
        expect(screen.queryByTestId('podium-cup')).not.toBeInTheDocument();
    });

    it('never shrinks: a long name is cut, not a mark', () => {
        renderMarks({sponsor: true, podium: 2});
        expect(screen.getByTestId('player-marks').className).toContain('shrink-0');
    });
});
