// The board's look of this browser (task 48.13, step 25): read from localStorage at start (an unknown key falls back to
// the default), shown and saved on a choice, so the next page and the next visit read the same.

import {act, renderHook} from '@testing-library/react';
import {afterEach, describe, expect, it} from 'vitest';
import {BOARD_THEMES, PIECE_SETS, getSavedBoardThemeKey, getSavedPieceSetKey} from '../../config/boardAppearance';
import {useBoardLook} from '../useBoardLook';

const [firstTheme, otherTheme] = Object.keys(BOARD_THEMES);
const [firstSet, otherSet] = Object.keys(PIECE_SETS);

afterEach(() => localStorage.clear());

describe('useBoardLook', () => {
    it('starts from the saved look', () => {
        localStorage.setItem('regence_board_theme', otherTheme);
        localStorage.setItem('regence_piece_set', otherSet);
        const {result} = renderHook(() => useBoardLook());
        expect([result.current.themeKey, result.current.pieceSetKey]).toEqual([otherTheme, otherSet]);
    });

    it('an unknown saved key gives the default look', () => {
        localStorage.setItem('regence_board_theme', 'no-such-theme');
        const {result} = renderHook(() => useBoardLook());
        expect(result.current.themeKey).toBe(getSavedBoardThemeKey());
        expect(BOARD_THEMES[result.current.themeKey]).toBeDefined();
    });

    it('a choice is shown and saved', () => {
        const {result} = renderHook(() => useBoardLook());
        act(() => result.current.chooseTheme(firstTheme === result.current.themeKey ? otherTheme : firstTheme));
        act(() => result.current.choosePieceSet(firstSet === result.current.pieceSetKey ? otherSet : firstSet));
        expect(getSavedBoardThemeKey()).toBe(result.current.themeKey);
        expect(getSavedPieceSetKey()).toBe(result.current.pieceSetKey);
        const again = renderHook(() => useBoardLook()).result.current;
        expect([again.themeKey, again.pieceSetKey]).toEqual([result.current.themeKey, result.current.pieceSetKey]);
    });
});
