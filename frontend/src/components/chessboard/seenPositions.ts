// --- FILE: frontend/src/components/chessboard/seenPositions.ts ---
// The positions a bot is told about with its move request (task 41.45): the FENs of the game since its last irreversible move
// (a pawn move or a capture - no position before it can come back), oldest first, at most MAX_SEEN_POSITIONS (the server's
// bound, src/services/bots/repetition.py). With them a winning bot does not repeat a position into a draw.

import type {BoardRules} from './rules';

// The server's bound on the positions of one request (repetition.MAX_SEEN_POSITIONS).
export const MAX_SEEN_POSITIONS = 120;

/** The game's positions since its last irreversible move, oldest first; the current one included. */
export function positionsSinceIrreversible(game: BoardRules): string[] {
    const moves = game.history({verbose: true});
    const positions: string[] = [];
    for (let i = moves.length - 1; i >= 0; i--) {
        positions.push(moves[i].after);
        if (moves[i].piece === 'p' || moves[i].captured) break;
        if (i === 0) positions.push(moves[0].before);
    }
    if (moves.length === 0) positions.push(game.fen());
    return positions.reverse().slice(-MAX_SEEN_POSITIONS);
}
