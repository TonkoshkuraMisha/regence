// When the player may still take "berserk" (task 33.3) in an arena game: before their own first move, once, while the game
// runs. The count of one side's moves mirrors the server's moves_made_by (src/services/game_state.py, which refuses a late
// berserk with berserk_too_late): the side to move started the game when the number of plies is even, so a game from a
// position that starts with Black is counted right (task 42.1). The arena's own permission (berserk_allowed) and the
// marks come from the game events (gameEvents.ts).

import {otherColor} from './boardUtils';

/** How many moves `color` has made after `plies` half-moves, with `turn` to move now. */
export function movesMadeBy(plies: number, turn: 'w' | 'b', color: 'white' | 'black'): number {
    const toMove = turn === 'w' ? 'white' : 'black';
    const starter = plies % 2 === 0 ? toMove : otherColor(toMove);
    return color === starter ? Math.ceil(plies / 2) : Math.floor(plies / 2);
}

export interface BerserkWindow {
    /** One's own game against a human. */
    ownPvpGame: boolean;
    /** The arena allows berserk in this game. */
    allowed: boolean;
    finished: boolean;
    /** The player has already taken it. */
    taken: boolean;
    plies: number;
    turn: 'w' | 'b';
    myColor: 'white' | 'black';
}

/** The berserk button is offered: an arena game that allows it, still running, not taken, before one's first move. */
export function canBerserkNow(w: BerserkWindow): boolean {
    return w.ownPvpGame && w.allowed && !w.finished && !w.taken && movesMadeBy(w.plies, w.turn, w.myColor) === 0;
}
