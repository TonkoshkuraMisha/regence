// The coordinates on the board's edge squares (task 48.13, step 44): the rank on the left file, the file on the bottom
// rank, by the orientation, in the theme's colour for the square's shade.

import {render} from '@testing-library/react';
import {describe, expect, it} from 'vitest';
import {boardThemeOf} from '../../../config/boardAppearance';
import {boardAxes} from '../boardUtils';
import {SquareCoordinates} from '../SquareCoordinates';

const theme = boardThemeOf(null);
const labels = (file: string, rank: string, flipped: boolean, isDark = false) => {
    const {files, ranks} = boardAxes(flipped);
    const {container} = render(<SquareCoordinates file={file} rank={rank} files={files} ranks={ranks} isDark={isDark} theme={theme}/>);
    return Array.from(container.querySelectorAll('span')).map((s) => s.textContent);
};

describe('SquareCoordinates', () => {
    it("White's view: a1 has both labels, a5 the rank, e1 the file, e5 none", () => {
        expect(labels('a', '1', false)).toEqual(['1', 'a']);
        expect(labels('a', '5', false)).toEqual(['5']);
        expect(labels('e', '1', false)).toEqual(['e']);
        expect(labels('e', '5', false)).toEqual([]);
    });

    it("Black's view: the corner with both labels is h8", () => {
        expect(labels('h', '8', true)).toEqual(['8', 'h']);
        expect(labels('a', '1', true)).toEqual([]);
    });

    it("the label takes the theme's colour for the square's shade", () => {
        const {files, ranks} = boardAxes(false);
        const {container} = render(<SquareCoordinates file="a" rank="1" files={files} ranks={ranks} isDark theme={theme}/>);
        const span = container.querySelector('span') as HTMLSpanElement;
        const probe = document.createElement('span');
        probe.style.color = theme.coordDark;
        expect(span.style.color).toBe(probe.style.color);
    });
});
