// The promotion window near the board edge (production bug 06.12.2026): on a flipped board the b1 square stands at the
// right edge; the window was centred with a clamp, an absolute box there shrank to the space left of it and the four
// piece buttons overlapped. Now it keeps its natural width and is anchored so it never leaves the board. jsdom has no
// layout, so the test checks the rule (anchor and shift are the same percent, the width is not squeezed) on every file.

import {fireEvent, render, screen} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {PromotionDialog, promotionAnchorPercent} from '../PromotionDialog';

const FILES = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h'];
const RANKS = ['8', '7', '6', '5', '4', '3', '2', '1'];

function renderDialog(to: string, flipped: boolean, onSelect = vi.fn()) {
    render(
        <PromotionDialog
            pendingPromotion={{from: `${to[0]}2`, to, color: 'b'}}
            displayedFiles={flipped ? [...FILES].reverse() : FILES}
            displayedRanks={flipped ? [...RANKS].reverse() : RANKS}
            renderPieceSvg={(piece) => <span>{piece.type}</span>}
            onSelect={onSelect}
            onCancel={vi.fn()}
        />,
    );
    return screen.getByTestId('promotion-dialog');
}

describe('PromotionDialog', () => {
    it('the anchor of the edge files touches the board edges, the middle ones are near the centre', () => {
        expect(promotionAnchorPercent(0)).toBe(6.25);
        expect(promotionAnchorPercent(7)).toBe(93.75);
        expect(promotionAnchorPercent(3)).toBe(43.75);
    });

    it.each([
        ['b1', true, 81.25],   // the bug: black's view, b1 next to the right edge
        ['a1', true, 93.75],   // black's view, the right edge itself
        ['h1', true, 6.25],    // the case that looked fine: h1 at the left edge
        ['a8', false, 6.25],
        ['h8', false, 93.75],
    ])('%s (flipped %s): the window is anchored at %s%% and shifted by the same percent of its width', (to, flipped, p) => {
        const dialog = renderDialog(to as string, flipped as boolean);
        expect(dialog.style.left).toBe(`${p}%`);
        expect(dialog.style.transform).toBe(`translateX(-${p}%)`);
        // Natural width, capped by the board: it is not squeezed into the space beside the anchor.
        expect(dialog.className).toContain('w-max');
        expect(dialog.className).toContain('max-w-full');
    });

    it('a promotion on the far rank opens the window from the top edge', () => {
        expect(renderDialog('e8', false).style.top).toBe('6%');
    });

    it('all four pieces are offered and a click chooses one', () => {
        const onSelect = vi.fn();
        renderDialog('b1', true, onSelect);
        const buttons = screen.getAllByRole('button').filter((b) => !b.getAttribute('aria-label'));
        expect(buttons).toHaveLength(4);
        fireEvent.click(buttons[1]);
        expect(onSelect).toHaveBeenCalledWith('n');
    });
});
