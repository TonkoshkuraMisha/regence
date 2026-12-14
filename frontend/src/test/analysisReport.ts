// A full review report for tests (task 48.16): the client checks the report against the server's
// FullGameAnalysisResponse (services/analysis.ts, isAnalysisReport), so a fixture names only what the test is about and
// this fills the rest with the neutral values a real report carries.

import type {FullGameAnalysisReport, MoveEvaluationItem, SideSummaryStats} from '../components/gameViewer/viewerModel';

/** One side's totals: the given accuracy, no counted moves. */
export function reportSide(over: Partial<SideSummaryStats> = {}): SideSummaryStats {
    return {accuracy: 0, best: 0, good: 0, inaccuracies: 0, mistakes: 0, blunders: 0, avg_cp_loss: 0, ...over};
}

/** One reviewed move: the given fields over a quiet best move. */
export function reportMove(over: Partial<MoveEvaluationItem> & Pick<MoveEvaluationItem, 'ply' | 'san'>): MoveEvaluationItem {
    return {
        move_number: Math.ceil(over.ply / 2), color: over.ply % 2 ? 'white' : 'black', uci: '', eval_cp: 0,
        eval_display: '0.0', mate: null, best_move_uci: null, cp_loss: 0, classification: 'Best', symbol: '!', ...over,
    };
}

/** A report: sides and moves may be given partly, the rest is filled. */
export function analysisReport(over: {
    game_id?: number;
    white?: Partial<SideSummaryStats>;
    black?: Partial<SideSummaryStats>;
    moves?: (Partial<MoveEvaluationItem> & Pick<MoveEvaluationItem, 'ply' | 'san'>)[];
    summary?: FullGameAnalysisReport['summary'];
}): FullGameAnalysisReport {
    return {
        game_id: over.game_id ?? 1, engine: 'test', white: reportSide(over.white), black: reportSide(over.black),
        moves: (over.moves ?? []).map(reportMove), summary: over.summary ?? null,
    };
}
