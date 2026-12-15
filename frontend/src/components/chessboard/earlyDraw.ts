// --- FILE: frontend/src/components/chessboard/earlyDraw.ts ---
// The arena's early-draw rule as the player sees it (task 46.6, review finding K-5/R-8): an agreed draw before the
// server's threshold brings no arena points. The threshold is the server's (early_draw_plies in match_found and the game
// snapshot, src/services/arena.early_draw_plies; 0 - no such rule, e.g. a Swiss round or a game outside an arena), so
// the warning and the scoring cannot disagree. Shown under "Draw" and in the banner of an incoming draw offer.

/** Whether a draw agreed now would bring no arena points: the game has fewer half-moves than the threshold. */
export function drawWouldScoreNothing(plies: number, earlyDrawPlies: number): boolean {
    return earlyDrawPlies > 0 && plies < earlyDrawPlies;
}

/** The move number the warning names: 20 half-moves are "move 10" (the server's threshold is an even number of plies). */
export function earlyDrawMoves(earlyDrawPlies: number): number {
    return Math.ceil(earlyDrawPlies / 2);
}
