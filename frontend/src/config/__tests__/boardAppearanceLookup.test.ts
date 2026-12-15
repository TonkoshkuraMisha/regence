// --- FILE: frontend/src/config/__tests__/boardAppearanceLookup.test.ts ---
// The board theme and piece set of a key (task 48.13, step 15): one lookup with one fallback, used by every board.
// Before, ten places wrote the fallback themselves (the walnut board, the default set).

import {describe, expect, it} from 'vitest';
import {
    BOARD_THEMES,
    DEFAULT_BOARD_THEME,
    DEFAULT_PIECE_SET,
    PIECE_SETS,
    boardThemeOf,
    getHarmoniousPieceStyle,
    getPieceSvgUrl,
    pieceSetOf,
} from '../boardAppearance';

describe('boardThemeOf and pieceSetOf', () => {
    it('a known key gives its own theme and set', () => {
        const theme = Object.keys(BOARD_THEMES).find((key) => key !== DEFAULT_BOARD_THEME)!;
        const set = Object.keys(PIECE_SETS).find((key) => key !== DEFAULT_PIECE_SET)!;
        expect(boardThemeOf(theme)).toBe(BOARD_THEMES[theme]);
        expect(pieceSetOf(set)).toBe(PIECE_SETS[set]);
    });

    it('an unknown, empty or missing key gives the defaults', () => {
        for (const key of ['no-such-theme', '', null, undefined]) {
            expect(boardThemeOf(key)).toBe(BOARD_THEMES[DEFAULT_BOARD_THEME]);
            expect(pieceSetOf(key)).toBe(PIECE_SETS[DEFAULT_PIECE_SET]);
        }
    });

    it('the piece image and style of an unknown set are the default set\'s', () => {
        expect(getPieceSvgUrl('no-such-set', 'w', 'k')).toBe(getPieceSvgUrl(DEFAULT_PIECE_SET, 'w', 'k'));
        expect(getHarmoniousPieceStyle('no-such-set', 'no-such-theme', 'b'))
            .toEqual(getHarmoniousPieceStyle(DEFAULT_PIECE_SET, DEFAULT_BOARD_THEME, 'b'));
    });
});
