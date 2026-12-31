// --- FILE: frontend/src/components/chessboard/ownMove.ts ---
// What follows the player's own move on the board, by pure rules (task 48.13, step 114; it was inline in
// Chessboard.tsx's executeMove): whether a promotion first opens the choice window, whether the bot game's increment is
// added, whether the move sounds here, whether the coach looks at it, and where the move goes - to the server (a game
// against a person), to the correspondence game, to the end of the bot game, or nowhere (the free board, a bot game that
// goes on). Input: the board's state and whether the new position ends the game. executeMove does the work.

/** The board's state the plan reads. */
export interface OwnMoveState {
    /** The server runs the game (against a person). */
    serverGame: boolean;
    /** A correspondence game is on the board. */
    correspondence: boolean;
    /** A bot game is on the board. */
    botGame: boolean;
    /** A counted (ladder or tournament) bot game: no coach. */
    countedBotGame: boolean;
    /** The new position ends the game (mate, stalemate, a draw by the rules). */
    positionOver: boolean;
}

/** What executeMove does after the move is on the board. */
export interface OwnMovePlan {
    /** The bot game's increment for the player. */
    increment: boolean;
    /** The move's sound here: not in a server game (the server's echo plays it) and not on the final move (only the
     * outcome is played then). */
    sound: boolean;
    /** The coach looks at the move: engine help, so never against a person (live or by correspondence), never in a
     * counted bot game, and not on the final move. */
    coach: boolean;
    /** Where the move goes. */
    goes: 'server' | 'correspondence' | 'botGameOver' | null;
}

/** The plan after the player's own move. */
export function ownMovePlan(s: OwnMoveState): OwnMovePlan {
    let goes: OwnMovePlan['goes'] = null;
    if (s.serverGame) goes = 'server';
    else if (s.correspondence) goes = 'correspondence';
    else if (s.botGame && s.positionOver) goes = 'botGameOver';
    return {
        increment: s.botGame,
        sound: !s.serverGame && !s.positionOver,
        coach: !s.serverGame && !s.correspondence && !s.countedBotGame && !s.positionOver,
        goes,
    };
}

/** A promotion opens the choice window first: a pawn reaching the last rank with no piece chosen yet, unless it is a
 * premove (a premove promotes as it was set). */
export function opensPromotionChoice(pawnPromotes: boolean, chosen: boolean, premove: boolean): boolean {
    return pawnPromotes && !chosen && !premove;
}
