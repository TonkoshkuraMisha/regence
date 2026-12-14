// --- FILE: frontend/src/services/analysis.ts ---
// Game viewing and analysis: the game's PGN (own — /api/v1/profile/games/{id}/pgn, from the library — /library/games/{id}/pgn,
// imported — /imports/games/{id}/pgn) and engine analysis: GET — a ready analysis from the cache, POST — start it
// (/api/v1/analysis/game/{id}, src/api/analysis.py; for imported games — /imports/games/{id}/analysis). Analysis is engine
// help: during the player's own game against a human the server does not provide it (src/api/fair_play.py); the client just shows the refusal.
// Used by GameViewer.tsx (viewing) and chessboard/GameSummaryPanel.tsx (post-game summary). Requests — http.ts; the report is
// checked on arrival (isAnalysisReport, task 48.16).

import type {FullGameAnalysisReport, MoveEvaluationItem, SideSummaryStats} from '../components/gameViewer/viewerModel';
import type {MessageKey} from '../i18n';
import type {CoachComment} from './coach';
import type {GameSummary} from './gameSummary';
import {apiChecked, apiFetch, apiUrl} from './http';
import {quietFailure} from './failures';
import {arrayOf, isNumber, isRecord, isString, nullable, shape} from './responseShape';
import type {Guard} from './responseShape';

/** Where the game comes from: played on the site (and the masters archive), the book library, or a player's import. */
export type GameSource = 'played' | 'library' | 'imported';

/** PGN path of a game by its source. */
function pgnPath(source: GameSource, id: number | string): string {
    if (source === 'library') return `/library/games/${id}/pgn`;
    if (source === 'imported') return `/imports/games/${id}/pgn`;
    return `/profile/games/${id}/pgn`;
}

/** Analysis path: imported games have their own, the rest use the shared engine analysis. */
const analysisPath = (source: GameSource, id: number | string) =>
    (source === 'imported' ? `/imports/games/${id}/analysis` : `/analysis/game/${id}`);

/**
 * The review report, checked on arrival (task 48.16) against FullGameAnalysisResponse (src/schemas/analysis.py): the
 * totals and every move field the viewer draws are required. The coach's sentences and arrows, and the summary's game
 * type, are only checked as lists and words here: coachSentences and isSummaryKind already skip what this client does
 * not know (a server newer than the client).
 */
const isSide: Guard<SideSummaryStats> = shape<SideSummaryStats>({
    accuracy: isNumber, best: isNumber, good: isNumber, inaccuracies: isNumber, mistakes: isNumber, blunders: isNumber,
    avg_cp_loss: isNumber,
});
const isCoach: Guard<CoachComment> = shape<CoachComment>({comment: arrayOf(isRecord)},
    {arrows: arrayOf(isRecord), highlights: arrayOf(isRecord)});
const isMove: Guard<MoveEvaluationItem> = shape<MoveEvaluationItem>({
    ply: isNumber, move_number: isNumber, color: isString, san: isString, uci: isString, eval_cp: isNumber,
    eval_display: isString, cp_loss: isNumber, classification: isString, symbol: isString,
}, {mate: nullable(isNumber), best_move_uci: nullable(isString), coach: nullable(isCoach)});
const isMoments = shape<GameSummary['white']>({}, {best_ply: nullable(isNumber), worst_ply: nullable(isNumber)});
const isSummary: Guard<GameSummary> = shape<GameSummary>({
    kind: isString, lead_changes: isNumber, equal_share: isNumber, white: isMoments, black: isMoments,
}, {
    turning_point_ply: nullable(isNumber),
    missed: arrayOf(shape<NonNullable<GameSummary['missed']>[number]>({ply: isNumber, color: isString, cp: isNumber})),
});
export const isAnalysisReport: Guard<FullGameAnalysisReport> = shape<FullGameAnalysisReport>({
    game_id: isNumber, engine: isString, white: isSide, black: isSide, moves: arrayOf(isMove),
}, {summary: nullable(isSummary)});
/** GET answers null while there is no current review. */
const isCachedReport = nullable(isAnalysisReport);

export const analysisApi = {
    /** PGN URL for the «download» link. */
    pgnUrl: (source: GameSource, id: number | string) => apiUrl(pgnPath(source, id)),
    /** The game's PGN text. */
    pgn: async (source: GameSource, id: number | string) => (await apiFetch(pgnPath(source, id), {}, 'viewer.loadFailed')).text(),
    /** Ready analysis from the cache; none or a failure — null (the analysis can be started with a button). */
    cached: (source: GameSource, id: number | string) =>
        apiChecked(analysisPath(source, id), isCachedReport).catch(quietFailure('analysis report')),
    /**
     * Start the analysis; a refusal (engine busy, limit, own game in progress) — UiError with text by the server code;
     * fallback — refusal text without a code.
     */
    run: (source: GameSource, id: number | string, fallback: MessageKey = 'viewer.analysisFailed') =>
        apiChecked(analysisPath(source, id), isAnalysisReport, {method: 'POST'}, fallback),
};
