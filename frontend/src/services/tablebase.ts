// --- FILE: frontend/src/services/tablebase.ts ---
// Endgame tablebases (task 14.4): POST /analysis/tablebase — the position result for the side to move and its
// best move (the perfect defender answers it). Subject to the fair-play rule.
// Route — src/api/analysis.py, calculation — src/services/tablebase.py: the server queries a tablebase service
// at TABLEBASE_URL (only the position leaves), and the answer is cached in the server process's memory. A position with more pieces than the
// tablebases cover is rejected by the server with code tablebase_too_many_pieces. An unavailable tablebase service is replaced by a Stockfish
// evaluation (source: 'engine', dtm and dtz — null, maybe-* categories — a disputed evaluation); with no engine either —
// tablebase_unavailable. The trainer's verdict on the answer — trainerVerdict.
// The trainers' computer side at a chosen strength (task 48.26): with a level, best is its reply
// (src/services/endgame_opponent.py); with ignoreFifty the 50-move rule is left out (the clock is zeroed for the
// lookup, "cursed" categories come back as plain wins and losses).
// A trainer asks once per move of the player; a refusal by the request limit (engine_rate_limited, a 429 with
// retry_after) is waited out and asked again by probeTablebasePatiently (task 48.44), so fast play is slowed down for a
// few seconds instead of losing the move.

import {apiRequest} from './http';
import {UiError} from './apiErrors';

/** The longest pause before asking again after a refusal by the request limit, ms: retry_after is capped by it. */
export const LIMIT_WAIT_MAX_MS = 10_000;
/** How many times a trainer asks again after refusals by the request limit before it shows the refusal. */
export const LIMIT_RETRIES = 3;

/** Best move per tablebase; category, dtm and dtz are passed as is from the tablebase service response for this move. */
export interface TablebaseMove {
    uci: string;
    san: string;
    category: string | null;
    dtm: number | null;
    dtz: number | null;
}

/** Tablebase answer for a position. */
export interface TablebaseProbe {
    /** win | loss | draw | cursed-win | blessed-loss | maybe-win | maybe-loss | unknown — for the side to move. */
    category: string | null;
    /** Distance to mate (dtm) and to the 50-move counter reset (dtz) — in plies; null — the tablebases do not know. */
    dtm: number | null;
    dtz: number | null;
    /** Best move of the side to move (first in the tablebase service response); null — no moves in the response. */
    best: TablebaseMove | null;
    /** tablebase — an exact tablebase answer; engine — tablebases unavailable, the engine evaluation answered. */
    source: 'tablebase' | 'engine';
}

/**
 * Outcome of the player's move in the endgame trainer by the answer for the opponent (who moves): continue — play on,
 * winLost — the win is lost, drawLost — the draw is lost. Strict for exact tablebases: for a win the opponent must
 * be losing. For an engine evaluation the game is cut off only by a clear verdict (draw / win); a disputed maybe-* evaluation is
 * not grounds to count a mistake.
 */
export function trainerVerdict(probe: TablebaseProbe, winning: boolean): 'continue' | 'winLost' | 'drawLost' {
    const category = probe.category;
    if (probe.source === 'engine') {
        if (winning) return category === 'draw' || category === 'win' ? 'winLost' : 'continue';
        return category === 'win' ? 'drawLost' : 'continue';
    }
    if (winning) return category !== 'loss' ? 'winLost' : 'continue';
    return category === 'win' || category === 'maybe-win' ? 'drawLost' : 'continue';
}

/** Strengths of the trainers' computer side, weakest first: the server plays the tablebase's best move with the level's
 * probability, otherwise another move of the same result (src/services/endgame_opponent.py, LEVELS). */
export const OPPONENT_LEVELS = ['novice', 'club', 'strong', 'perfect'] as const;
export type OpponentLevel = typeof OPPONENT_LEVELS[number];

/** Options of a trainer's query: the computer side's level and whether the 50-move rule is left out. */
export interface ProbeOptions {
    level?: OpponentLevel;
    ignoreFifty?: boolean;
}

/** Tablebase query by position (FEN). A server refusal, including the ban during a game, is a UiError with text by code. */
export function probeTablebase(fen: string, options: ProbeOptions = {}): Promise<TablebaseProbe> {
    const body: Record<string, unknown> = {fen};
    if (options.level) body.level = options.level;
    if (options.ignoreFifty) body.ignore_fifty = true;
    return apiRequest<TablebaseProbe>('/analysis/tablebase', {method: 'POST', body: JSON.stringify(body)});
}

/** The pause a refusal by the request limit asks for, ms (retry_after, at least 1 s, at most LIMIT_WAIT_MAX_MS); null for
 * any other failure, which asking again would not cure. */
export function limitWaitMs(err: unknown): number | null {
    if (!(err instanceof UiError) || !('key' in err.ui) || err.ui.key !== 'serverErrors.engine_rate_limited') return null;
    const seconds = Number(err.ui.params?.retry_after);
    return Math.min(Number.isFinite(seconds) && seconds >= 1 ? seconds * 1000 : 1000, LIMIT_WAIT_MAX_MS);
}

/**
 * probeTablebase that waits out a refusal by the request limit and asks again (at most LIMIT_RETRIES times): onWait is
 * told how long each pause is, so the trainer can say why its reply is late; stillWanted, asked after each pause, stops
 * the retries of an answer nobody waits for any more (the attempt started again, the page closed) - the refusal is then
 * thrown. Any other failure is thrown at once.
 */
export async function probeTablebasePatiently(fen: string, options: ProbeOptions = {},
                                              onWait?: (ms: number) => void,
                                              stillWanted: () => boolean = () => true): Promise<TablebaseProbe> {
    for (let retry = 0; ; retry++) {
        try {
            return await probeTablebase(fen, options);
        } catch (err) {
            const wait = limitWaitMs(err);
            if (wait === null || retry >= LIMIT_RETRIES) throw err;
            onWait?.(wait);
            await new Promise((resolve) => setTimeout(resolve, wait));
            if (!stillWanted()) throw err;
        }
    }
}
