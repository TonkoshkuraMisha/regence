// The board's look chosen in this browser (task 48.13, step 25): the board theme and the piece set, read from and saved
// to localStorage (config/boardAppearance.ts, nothing goes to the server). The play board and the settings page each kept
// a copy of this; the game viewer has its own rule (a separate review look, task 18.3) and stays as it is.

import {useCallback, useState} from 'react';
import {getSavedBoardThemeKey, getSavedPieceSetKey, saveBoardThemeKey, savePieceSetKey} from '../config/boardAppearance';

export interface BoardLook {
    themeKey: string;
    pieceSetKey: string;
    /** Shows and saves a board theme. */
    chooseTheme: (themeId: string) => void;
    /** Shows and saves a piece set. */
    choosePieceSet: (setId: string) => void;
}

export function useBoardLook(): BoardLook {
    const [themeKey, setThemeKey] = useState<string>(() => getSavedBoardThemeKey());
    const [pieceSetKey, setPieceSetKey] = useState<string>(() => getSavedPieceSetKey());
    const chooseTheme = useCallback((themeId: string) => {
        setThemeKey(themeId);
        saveBoardThemeKey(themeId);
    }, []);
    const choosePieceSet = useCallback((setId: string) => {
        setPieceSetKey(setId);
        savePieceSetKey(setId);
    }, []);
    return {themeKey, pieceSetKey, chooseTheme, choosePieceSet};
}
