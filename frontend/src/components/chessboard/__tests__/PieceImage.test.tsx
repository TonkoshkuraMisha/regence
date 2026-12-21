// The piece drawn on a square (task 48.13, step 37): the chosen set's SVG, the piece named in the alt text, the data-piece
// hook, and the transform transition only where asked (the play board).

import {render, screen} from '@testing-library/react';
import {describe, expect, it} from 'vitest';
import {getPieceSvgUrl} from '../../../config/boardAppearance';
import {PieceImage} from '../PieceImage';

describe('PieceImage', () => {
    it("draws the set's image of the piece with its name and data-piece", () => {
        const {container} = render(<PieceImage piece={{type: 'n', color: 'w'}} pieceSet="cburnett" boardTheme="brown"/>);
        const img = container.querySelector('img')!;
        expect(img.getAttribute('src')).toBe(getPieceSvgUrl('cburnett', 'w', 'n'));
        expect(img.getAttribute('data-piece')).toBe('wn');
        expect(img.getAttribute('draggable')).toBe('false');
        expect(screen.getByRole('img').getAttribute('alt')).toBeTruthy();
        expect(img.className).not.toContain('transition-transform');
    });

    it('the play board asks for the short transform transition', () => {
        const {container} = render(<PieceImage piece={{type: 'q', color: 'b'}} pieceSet="cburnett" boardTheme="brown" animated/>);
        expect(container.querySelector('img')!.className).toContain('transition-transform duration-75');
    });
});
