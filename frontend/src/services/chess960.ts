// --- FILE: frontend/src/services/chess960.ts ---
// Fischer random chess against a bot: GET /api/v1/chess960/new[number] — the setup, POST /move — the player's move and the bot's reply,
// POST /bot-move — the bot's first move as White (src/api/chess960.py, rules — src/services/chess960.py). The server does not store
// the game: the position and moves are sent in full each time. The bot's move is engine help: during the player's own game against a human
// the server does not give it (src/api/fair_play.py). Used by chess960/Chess960Page.tsx. Request and errors — http.ts; every
// answer is checked on arrival (apiChecked, task 48.16).

import {apiChecked} from './http';
import {arrayOf, isBoolean, isNumber, isString, nullable, shape} from './responseShape';
import type {Guard} from './responseShape';

/** State of a 960 game from the server response. */
export interface State960 {
    number: number;
    fen: string;
    moves: string[];
    sans: string[];
    result: string | null;
    termination: string | null;
    bot_move: string | null;
    check: boolean;
}

/**
 * The game state as _state (src/api/chess960.py) sends it, checked on arrival (task 48.16): a broken one is the page's
 * error line, and the board keeps the position it had instead of drawing «undefined».
 */
const isState960: Guard<State960> = shape<State960>({
    number: isNumber, fen: isString, moves: arrayOf(isString), sans: arrayOf(isString), result: nullable(isString),
    termination: nullable(isString), bot_move: nullable(isString), check: isBoolean,
});

/** Request to /chess960{path}: without a body — GET (new position), with a body — POST (move or bot move). */
export const chess960Call = (path: string, body?: object) =>
    apiChecked(`/chess960${path}`, isState960, body ? {method: 'POST', body: JSON.stringify(body)} : {});

/** A finished Fischer game for the archive viewer: `fens[i]` is the position after ply i (`fens[0]` is the start). */
export interface Archive960 {
    game_id: number;
    start_fen: string;
    fens: string[];
    moves: string[];
    sans: string[];
    result: string | null;
}

/** Engine evaluation of each archive position, centipawns from White's point of view (GET /chess960/archive/{id}/analysis). */
export interface Analysis960 {
    game_id: number;
    scores: number[];
    complete: boolean;
}

/** The archive record (Record.view, src/services/chess960.py) and its engine scores, checked on arrival (task 48.16). */
export const isArchive960: Guard<Archive960> = shape<Archive960>({
    game_id: isNumber, start_fen: isString, fens: arrayOf(isString), moves: arrayOf(isString), sans: arrayOf(isString),
    result: nullable(isString),
});
const isAnalysis960: Guard<Analysis960> = shape<Analysis960>({game_id: isNumber, scores: arrayOf(isNumber), complete: isBoolean});

/** The replay record of a finished Fischer game (GET /chess960/archive/{id}); another variant is a not_chess960_game error. */
export const chess960Archive = (gameId: number | string) => apiChecked(`/chess960/archive/${gameId}`, isArchive960);

/** Engine evaluation of a finished Fischer game (engine work: rate limit, fair play, may answer engine_busy). */
export const chess960Analysis = (gameId: number | string) => apiChecked(`/chess960/archive/${gameId}/analysis`, isAnalysis960);
