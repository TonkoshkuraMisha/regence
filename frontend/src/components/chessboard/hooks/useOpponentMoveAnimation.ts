// --- FILE: frontend/src/components/chessboard/hooks/useOpponentMoveAnimation.ts ---
// The opponent's move slides onto its square (task 18.4; task 48.13, step 8 - moved out of Chessboard.tsx unchanged).
// When the history grows by exactly one move of the opponent in a live game shown at its live position, the piece already
// stands on the new square and slides onto it from the old one: first {go: false} (the start), on the next frame
// {go: true} (the transition runs), after MOVE_ANIMATION_MS nothing. Moves paged through, several at once (a snapshot
// after a reconnect), one's own moves and a board with the animation turned off in the preferences do not animate.

import {useEffect, useRef, useState} from 'react';

/** How long the slide is shown; the board's CSS transition takes the same time. */
export const MOVE_ANIMATION_MS = 240;

export interface MoveAnimation {
    from: string;
    to: string;
    go: boolean;
}

/** A move of the history, as chess.js gives it: the squares and the colour that made it. */
interface HistoryMove {
    from: string;
    to: string;
    color: string;
}

/**
 * history - the game's moves; mine - the player's colour ('w' | 'b'); animate - the slide may run now: the preference is
 * on, the live position is shown and the game is one's own live game against a bot or a human.
 */
export function useOpponentMoveAnimation(history: readonly HistoryMove[], mine: 'w' | 'b', animate: boolean): MoveAnimation | null {
    const [moveAnim, setMoveAnim] = useState<MoveAnimation | null>(null);
    // The history length for which the animation has already been considered.
    const animatedHistoryLength = useRef(0);
    useEffect(() => {
        const previous = animatedHistoryLength.current;
        animatedHistoryLength.current = history.length;
        const last = history[history.length - 1];
        if (!animate || history.length !== previous + 1 || !last || last.color === mine) return;
        setMoveAnim({from: last.from, to: last.to, go: false});
        const frame = requestAnimationFrame(() => setMoveAnim((anim) => anim && {...anim, go: true}));
        const timer = setTimeout(() => setMoveAnim(null), MOVE_ANIMATION_MS);
        return () => {
            cancelAnimationFrame(frame);
            clearTimeout(timer);
            setMoveAnim(null);
        };
    }, [history.length]); // eslint-disable-line react-hooks/exhaustive-deps -- only a new move starts a slide
    return moveAnim;
}
