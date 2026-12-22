// --- FILE: frontend/src/components/chessboard/matchStart.ts ---
// What a snapshot of the player's own game sets beside its position (task 48.13, step 102; moved out of
// useGameSocket.applyMatchFoundSnapshot), as data - no React, no socket, no sound. The snapshot is match_found over the
// WebSocket or the answer of the my-active poll (src/api/websockets.py, _match_payload). Whether it applies at all and
// whether the game is new to the board is matchSnapshotStep (gameSnapshot.ts); this takes its answer, and the hook
// applies both. The rules:
// - the colour: Black only when the snapshot says so;
// - rated unless the server says it is not;
// - berserk, the early-draw threshold and the hourglass: a new game takes the snapshot's value or "none"; a snapshot of
//   the game already shown that does not name a mark (the HTTP poll) leaves it as the board knows it (undefined here);
// - the line under the board: a game with no move yet starts - the line "game started" for the player's colour (or the
//   opponent's draw offer that still stands), the start sound, and the start line taken away after a moment (task
//   39.60: a game in progress put on a fresh page does not sound like a new start); a game in progress shows the
//   opponent's standing offer, and otherwise an incoming offer shown earlier no longer stands.

import {berserkFrom} from './gameEvents';
import type {BerserkState, GameEvent} from './gameEvents';
import {incomingDrawOffer} from './gameSnapshot';
import {DRAW_OFFER_INCOMING} from './offerEvents';
import {status} from './status';
import type {GameStatus} from './status';

/** What a match snapshot does to the line under the board. */
export type MatchStatusStep =
    /** The game starts: show `status`, play the start sound, and take `startMessage` away after a moment. */
    | { kind: 'started'; status: GameStatus; startMessage: GameStatus }
    /** A game in progress where the opponent's draw offer still stands. */
    | { kind: 'drawOffered' }
    /** A game in progress without a standing offer: an incoming offer shown earlier is taken away. */
    | { kind: 'noOffer' };

/** What a match snapshot sets beside the position; an undefined mark stays as the board knows it. */
export interface MatchStart {
    color: 'white' | 'black';
    rated: boolean;
    berserk?: BerserkState;
    earlyDrawPlies?: number;
    hourglass?: boolean;
    status: MatchStatusStep;
}

/** What a match snapshot sets; movesPlayed - the moves of the position it puts on the board (0 when the board keeps its own). */
export function matchStart(data: GameEvent, isNewMatch: boolean, movesPlayed: number): MatchStart {
    const color = data.color === 'black' ? 'black' : 'white';
    const offered = incomingDrawOffer(data);
    let step: MatchStatusStep = offered ? {kind: 'drawOffered'} : {kind: 'noOffer'};
    if (isNewMatch && movesPlayed === 0) {
        const startMessage = status(color === 'white' ? 'status.gameStartedWhite' : 'status.gameStartedBlack');
        step = {kind: 'started', status: offered ? DRAW_OFFER_INCOMING : startMessage, startMessage};
    }
    return {
        color,
        rated: data.is_rated !== false,
        berserk: isNewMatch || data.berserk_allowed !== undefined ? berserkFrom(data) : undefined,
        earlyDrawPlies: isNewMatch || data.early_draw_plies !== undefined ? Number(data.early_draw_plies ?? 0) : undefined,
        hourglass: isNewMatch || data.hourglass !== undefined ? data.hourglass === true : undefined,
        status: step,
    };
}
