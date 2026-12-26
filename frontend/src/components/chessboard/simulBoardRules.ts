// --- FILE: frontend/src/components/chessboard/simulBoardRules.ts ---
// The pure rules of a simul's boards beside the main board (task 48.36, step 2): which board the host goes to next (the
// next one after the board on screen, in the simul's order, where it is the host's move; the boards go round), and
// whether the simul's list says the board on screen has moved on (its position differs from the one the board shows,
// so the board reads its game at once instead of waiting for its own slower poll). No network here: SimulBoards.tsx.

import type {SimulBoard} from '../../services/simuls';

/** How often the boards beside the main board are read while the simul runs (the arena's top boards use the same). */
export const SIMUL_BOARDS_POLL_MS = 3_000;

/** The host's next board to move after the one on screen (going round); null when no other board waits for the host. */
export function nextHostBoard(boards: SimulBoard[], currentGameId: number, hostColor: 'white' | 'black'): number | null {
    const start = boards.findIndex((board) => board.game_id === currentGameId);
    for (let step = 1; step <= boards.length; step++) {
        const board = boards[(Math.max(start, 0) + step) % boards.length];
        if (board.game_id !== currentGameId && board.status === 'active' && board.turn === hostColor) return board.game_id;
    }
    return null;
}

/** The simul's list shows the board on screen in another position than the board has: the game moved on. */
export function currentBoardMoved(boards: SimulBoard[], currentGameId: number, shownFen: string | null): boolean {
    const board = boards.find((candidate) => candidate.game_id === currentGameId);
    return Boolean(board && shownFen && board.fen.split(' ')[0] !== shownFen.split(' ')[0]);
}
