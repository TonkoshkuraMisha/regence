// --- FILE: frontend/src/services/uci.ts ---
// A move in UCI notation ("e2e4", "e7e8q") as chess.js and the board take it: the squares it goes from and to, and the
// promotion piece (the fifth letter). The server, the engine and the content files give moves in UCI; trainers,
// lessons, puzzles, the bots and the arrows on the boards each used to slice the string by hand (about 65 copies).
// Pure functions, no chess rules: whether the move is legal is chess.js's question.

/** The squares of a UCI move: from and to (an arrow, a last-move highlight). */
export function uciSquares(uci: string): { from: string; to: string } {
    return {from: uci.slice(0, 2), to: uci.slice(2, 4)};
}

/**
 * A UCI move for chess.js's move(): the squares and the promotion piece - the fifth letter, else defaultPromotion
 * (undefined unless given; some callers promote to a queen when the move names nothing).
 */
export function uciMove(uci: string, defaultPromotion?: string): { from: string; to: string; promotion: string | undefined } {
    return {...uciSquares(uci), promotion: uci[4] ?? defaultPromotion};
}
