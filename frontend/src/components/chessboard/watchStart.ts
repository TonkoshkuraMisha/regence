// --- FILE: frontend/src/components/chessboard/watchStart.ts ---
// The start of watching someone else's game (task 48.13, step 101; moved out of useGameSocket.ts): what the server's
// spectate_started answer (src/api/websockets.py) sets on the board, as data - no React, no socket, no sound. The hook
// (useGameSocket's handleSpectateStarted) first decides whether this tab applies the answer at all (serverRefusal.ts,
// spectateAnswerStep), then leaves its own game, applies this, loads the position (loadSnapshot, a Chess960 game by its
// pieces only) and plays the start sound. What a spectator never inherits - draw offers, an arena, a colour other than
// White - stays the hook's own. The rules:
// - the watched game and its own state version, so move events older than it are ignored;
// - rated unless the server says it is not; the berserk marks and the hourglass as the server names them;
// - the player bars as an event names them (gameSnapshot.ts, eventPlayer);
// - each clock: its own time, else the base time, else FALLBACK_BASE_TIME_MS - only a missing value falls back, so a
//   clock at zero stays at zero;
// - the line under the board names both players, or the colour of a side the server sends no name for.

import {berserkFrom} from './gameEvents';
import type {BerserkState, GameEvent} from './gameEvents';
import {eventPlayer, FALLBACK_BASE_TIME_MS} from './gameSnapshot';
import {messageParam, status} from './status';
import type {GameStatus} from './status';
import type {GamePlayer} from './types';

/** What the start of watching a game sets on the board. */
export interface WatchStart {
    gameId: number;
    /** The watched game's own state version (0 when the answer names none). */
    stateVersion: number;
    rated: boolean;
    berserk: BerserkState;
    hourglass: boolean;
    white: GamePlayer;
    black: GamePlayer;
    whiteTimeMs: number;
    blackTimeMs: number;
    /** A Chess960 game: its position loads by its pieces only. */
    chess960: boolean;
    /** The line under the board while the game is watched. */
    status: GameStatus;
}

/** One side's clock: its own time, else the base time, else FALLBACK_BASE_TIME_MS. */
function watchedClock(own: number | string | undefined, data: GameEvent): number {
    return Number(own ?? data.base_time_ms ?? FALLBACK_BASE_TIME_MS);
}

/** What a spectate_started answer sets on the board. */
export function watchStart(data: GameEvent): WatchStart {
    return {
        gameId: Number(data.game_id),
        stateVersion: Number(data.state_version ?? 0),
        rated: data.is_rated !== false,
        berserk: berserkFrom(data),
        hourglass: data.hourglass === true,
        white: eventPlayer('white', data),
        black: eventPlayer('black', data),
        whiteTimeMs: watchedClock(data.white_time_ms, data),
        blackTimeMs: watchedClock(data.black_time_ms, data),
        chess960: data.variant === 'chess960',
        status: status('status.spectating', {
            white: data.white_username || messageParam('common.white'),
            black: data.black_username || messageParam('common.black'),
        }),
    };
}
