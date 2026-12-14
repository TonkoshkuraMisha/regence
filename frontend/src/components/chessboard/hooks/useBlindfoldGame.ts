// --- FILE: frontend/src/components/chessboard/hooks/useBlindfoldGame.ts ---
// Blindfold play on the board (task 19.5; task 48.13, step 11 - moved out of Chessboard.tsx unchanged). A new game is
// blindfold once, at its start, if a level is armed and the game is unrated (config/blindfold.ts startBlindfold: the
// ladder, tournament and rated games stay ordinary). A finished friendly blindfold game against a human gets its mark in
// the archive once: POST /profile/games/{id}/blindfold with the level and the peeks (services/profile.ts; the server
// accepts it only from a participant of a finished unrated game); a bot game is marked when it is saved (useBotGame).

import {useEffect, useRef} from 'react';
import {startBlindfold, useBlindfold} from '../../../config/blindfold';
import type {BlindfoldState} from '../../../config/blindfold';
import {getToken} from '../../../services/authToken';
import {quietFailure} from '../../../services/failures';
import {profileApi} from '../../../services/profile';

export interface BlindfoldGame {
    /** One's own game is in progress (against a human or a bot), not a spectated or finished one. */
    liveGame: boolean;
    /** Moves of the game so far: blindfold is turned on only before the second move. */
    moves: number;
    /** The game may be blindfold: it is unrated. */
    unrated: boolean;
    /** A finished unrated game against a human to mark in the archive; null - nothing to mark. */
    finishedFriendlyGameId: number | null;
}

/** The blindfold state of the board, turned on at a game's start and marked in the archive at its end. */
export function useBlindfoldGame({liveGame, moves, unrated, finishedFriendlyGameId}: BlindfoldGame): BlindfoldState {
    const blind = useBlindfold();
    // Blindfold mode is already on for the game in progress (it is turned on once, at its start).
    const started = useRef(false);
    // The game for which the mark has already been sent to the archive, so as not to send it twice.
    const marked = useRef<number | null>(null);
    useEffect(() => {
        if (!liveGame) {
            started.current = false;
            return;
        }
        if (started.current || moves > 1) return;
        started.current = true;
        startBlindfold(unrated);
    }, [liveGame, moves, unrated]);
    useEffect(() => {
        const gameId = finishedFriendlyGameId;
        if (gameId === null || blind.level === 0 || marked.current === gameId) return;
        marked.current = gameId;
        if (!getToken()) return;
        profileApi.markBlindfold(gameId, blind.level, blind.peeks).catch(quietFailure('blindfold mark'));
    }, [finishedFriendlyGameId, blind.level, blind.peeks]);
    return blind;
}
