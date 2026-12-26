// --- FILE: frontend/src/components/chessboard/hooks/useOpponentMoveAnimation.ts ---
// The opponent's move slides onto its square (task 18.4; task 48.13, step 8 - moved out of Chessboard.tsx unchanged).
// When the history grows by exactly one move of the opponent in a live game shown at its live position, the piece already
// stands on the new square and slides onto it from the old one: first {go: false} (the start), on the next frame
// {go: true} (the transition runs), after MOVE_ANIMATION_MS nothing. Moves paged through, several at once (a snapshot
// after a reconnect), one's own moves and a board with the animation turned off in the preferences do not animate.
// Where the sliding piece starts, in squares from its new one, is the pure slideOffset (step 42).

import {useEffect, useRef, useState} from 'react';
import {squareCenter} from '../CoachArrowsOverlay';

/** One square's share of the board side, in the percent units squareCenter uses. */
const SQUARE_PERCENT = 12.5;

/** How long the slide is shown; the board's CSS transition takes the same time. */
export const MOVE_ANIMATION_MS = 240;

export interface MoveAnimation {
    from: string;
    to: string;
    go: boolean;
}

/**
 * The slide of the piece on `square`: how far it starts from its square, in squares (dx to the right, dy down, as drawn
 * for the orientation), and whether the transition runs. None for any other square or no animation.
 */
export function slideOffset(anim: MoveAnimation | null, square: string, flipped: boolean): { dx: number; dy: number; go: boolean } | null {
    if (anim?.to !== square) return null;
    const from = squareCenter(anim.from, flipped);
    const to = squareCenter(anim.to, flipped);
    if (!from || !to) return null;
    return {dx: (from.x - to.x) / SQUARE_PERCENT, dy: (from.y - to.y) / SQUARE_PERCENT, go: anim.go};
}

/**
 * A move of the history, as chess.js gives it: the squares and the colour that made it. A Fischer castling move (48.35)
 * is written onto the king's own rook; the king slides to its own target square instead.
 */
interface HistoryMove {
    from: string;
    to: string;
    color: string;
    castle?: {kingTo: string};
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
        setMoveAnim({from: last.from, to: last.castle?.kingTo ?? last.to, go: false});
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
