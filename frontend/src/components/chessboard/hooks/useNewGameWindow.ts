// --- FILE: frontend/src/components/chessboard/hooks/useNewGameWindow.ts ---
// The "New game" window (owner's scheme 18.11; task 48.13, step 10 - moved out of Chessboard.tsx unchanged). While a
// game is in progress or the player watches someone else's, the window cannot be shown; once a game has started (from
// the window or from the lobby) it closes by itself. It is hidden in the very render the game starts in: closed only by
// the effect, it stayed for one painted frame with its own game-status line next to the column's (task 39.25). The effect
// then forgets it was open, so it does not come back when the game ends.

import {useCallback, useEffect, useState} from 'react';

export interface NewGameWindow {
    /** The window is on screen. */
    shown: boolean;
    open: () => void;
    close: () => void;
}

/** gameRunning - one's own game is in progress or a game is being watched. */
export function useNewGameWindow(gameRunning: boolean): NewGameWindow {
    const [isOpen, setOpen] = useState(false);
    useEffect(() => {
        if (gameRunning) setOpen(false);
    }, [gameRunning]);
    const open = useCallback(() => setOpen(true), []);
    const close = useCallback(() => setOpen(false), []);
    return {shown: isOpen && !gameRunning, open, close};
}
