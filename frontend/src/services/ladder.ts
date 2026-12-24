// --- FILE: frontend/src/services/ladder.ts ---
// Club ladder (games against bots by rungs): GET /api/v1/bots/ladder — ladder rating and rungs,
// POST /bots/ladder/start — the current rung's opponent and colour (src/api/ladder.py, rules — src/services/ladder.py);
// the start carries the hall's time control, which the server keeps for the game (task 39.141), and answers the game's
// session id, which "Cancel" sends back so it cancels only that game (task 39.158).
// Login only. Used by chessboard/LadderPanel.tsx (ladder tab) and Chessboard.tsx (game start).
// Request and errors — http.ts; the progress and the start answers are checked on arrival against the server's models
// (src/api/ladder.py LadderState, LadderStartResponse; task 48.16): a broken answer is the panel's error line, not a crash.

import type {LadderOutcome} from '../components/chessboard/hooks/useBotGame';
import type {ControlFields} from '../config/timeControls';
import {apiChecked, apiRequest} from './http';
import {arrayOf, isBoolean, isNumber, isRecord, isString, nullable, shape} from './responseShape';
import type {Guard} from './responseShape';
import type {PersonalityConfig} from './personalities';

/** Ladder rung from the GET /bots/ladder response. */
export interface Rung {
    key: string;
    kind: 'historical' | 'archetype';
    /** id of a bot or archetype — the name in the player's language comes from the catalog. */
    id: string;
    rating: number;
    measured: boolean;
    /** skipped — weaker than the current one but not passed: the opponent is added to the ladder below the already passed one (server, ladder.py). */
    status: 'beaten' | 'current' | 'skipped' | 'locked';
}

/** GET /bots/ladder response: ladder rating, current rung number (0-based), all rungs. */
export interface LadderState {
    rating: number;
    games: number;
    step: number;
    total: number;
    rungs: Rung[];
    active_opponent: string | null;
}

/** Rung opponent: a historical bot (bot_id) or a workshop archetype (config — its sliders). */
export interface LadderOpponent {
    key: string;
    kind: 'historical' | 'archetype';
    id: string;
    rating: number;
    bot_id: string | null;
    config: PersonalityConfig | null;
}

/** POST /bots/ladder/start response: whom to play and with which colour. */
export interface LadderStart {
    opponent: LadderOpponent;
    color: 'white' | 'black';
    step: number;
    /** Result of the previous ladder game that was started and abandoned: the server counted it as a loss. */
    forfeited: LadderOutcome | null;
    /** The game's fair-play session id (task 39.158): "Cancel" names the game with it. Absent from an older server. */
    session_id?: string | null;
}

/** A rung and the ladder's progress (src/api/ladder.py RungOut, LadderState); a status word is checked as a string. */
export const isLadderState: Guard<LadderState> = shape<LadderState>({
    rating: isNumber, games: isNumber, step: isNumber, total: isNumber, active_opponent: nullable(isString),
    rungs: arrayOf(shape<Rung>({key: isString, kind: isString, id: isString, rating: isNumber, measured: isBoolean, status: isString})),
});

/** The result of an abandoned ladder game the server counted (src/services/ladder.py LadderOutcome). */
const isLadderOutcome: Guard<LadderOutcome> = shape<LadderOutcome>({
    counted: isBoolean, reason: nullable(isString), delta: isNumber, rating: isNumber, step: isNumber, promoted: isBoolean,
    opponent: isString,
});

/**
 * The start of a rung's game (src/api/ladder.py LadderStartResponse): the opponent - a bot id or an archetype's sliders,
 * either may be null - the colour, the rung and the forfeited previous game; the sliders are the server's own model.
 */
export const isLadderStart: Guard<LadderStart> = shape<LadderStart>({
    opponent: shape<LadderOpponent>({key: isString, kind: isString, id: isString, rating: isNumber},
        {bot_id: nullable(isString), config: nullable(isRecord)}),
    color: isString, step: isNumber,
}, {forfeited: nullable(isLadderOutcome), session_id: nullable(isString)});

export const ladderApi = {
    state: () => apiChecked('/bots/ladder', isLadderState, {}, 'ladder.loadFailed'),
    /**
     * Start a game of the current rung with the hall's time control; random — the server picks the colour. The server
     * keeps the control (task 39.141): the game's save must carry the same, and a win on the bot's time is judged by it.
     */
    start: (color: 'white' | 'black' | 'random', control: ControlFields) =>
        apiChecked('/bots/ladder/start', isLadderStart,
            {method: 'POST', body: JSON.stringify({color, ...control})}, 'ladder.startFailed'),
    /**
     * Cancel the game before the player's first move (task 44.7): no result, no rating; abort_too_late after it. The game
     * is named by its start's session id (task 39.158): when its session is gone - another ladder game started since, in
     * another tab - nothing is cancelled and the server refuses (ladder_game_abort_unavailable). Without an id (a game
     * started before the release) the open game is cancelled.
     */
    abort: (sessionId: string | null) => apiRequest<{ aborted: boolean }>(
        sessionId ? `/bots/ladder/abort?session_id=${encodeURIComponent(sessionId)}` : '/bots/ladder/abort',
        {method: 'POST'}, 'common.actionFailed'),
};
