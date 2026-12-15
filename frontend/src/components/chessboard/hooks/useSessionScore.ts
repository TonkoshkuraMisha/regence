// --- FILE: frontend/src/components/chessboard/hooks/useSessionScore.ts ---
// The session score in the hall's header (task 48.13, step 17): wins, losses and draws since the page was opened, not
// saved anywhere. A finished game counts by the player's own colour (resultOutcome, services/gameSummary.ts); a cancelled
// game ('*') counts for nothing. The colour is read through a ref, as the game hooks call record when the game ends and
// the colour of that moment is in the ref, not in a closure. The pure step is addOutcome; the hook only keeps the state.

import {useCallback, useState, type RefObject} from 'react';
import {resultOutcome, type GameOutcome} from '../../../services/gameSummary';

/** Wins, losses and draws of this page session. */
export interface SessionScore {
    wins: number;
    losses: number;
    draws: number;
}

export const EMPTY_SESSION_SCORE: SessionScore = {wins: 0, losses: 0, draws: 0};

const FIELD: Record<GameOutcome, keyof SessionScore> = {win: 'wins', loss: 'losses', draw: 'draws'};

/** The score after one more game: the field of its outcome grows by one; no outcome (a cancelled game) - unchanged. */
export function addOutcome(score: SessionScore, outcome: GameOutcome | 'none'): SessionScore {
    if (outcome === 'none') return score;
    const field = FIELD[outcome];
    return {...score, [field]: score[field] + 1};
}

/** The score and the callback that counts a finished game's result ('1-0', '0-1', '1/2-1/2', '*') for the player. */
export function useSessionScore(myColorRef: RefObject<'white' | 'black'>) {
    const [sessionStats, setSessionStats] = useState<SessionScore>(EMPTY_SESSION_SCORE);
    const updateSessionStats = useCallback((result: string) => {
        setSessionStats((prev) => addOutcome(prev, resultOutcome(result, myColorRef.current)));
    }, [myColorRef]);
    return {sessionStats, updateSessionStats};
}
