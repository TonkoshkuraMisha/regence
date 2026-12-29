// --- FILE: frontend/src/components/chessboard/botGameControls.ts ---
// What the player may do in a game against a bot, by pure rules (task 48.13, step 105; these were inline in
// Chessboard.tsx). Input: the board's state - the bot, whether the server runs a game (gameId), whether it is a ladder
// or a tournament game (useBotGame), whether it is over and whether the player has made a first move yet. No network.

/** The board's state the bot-game controls depend on. */
export interface BotGameState {
    /** A bot game is on the board (useBotGame's active bot). */
    botGame: boolean;
    /** The server runs a game on this board (a game against a person; then there is no bot game of the board's own). */
    serverGame: boolean;
    ladder: boolean;
    tournament: boolean;
    /** The game has a result. */
    over: boolean;
    /** The bot game has not seen the player's own first move yet (its clock does not run). */
    awaitsFirstMove: boolean;
}

/** The controls of a game against a bot. */
export interface BotGameControls {
    /** A counted game, ladder or tournament (task A.2): no coach, x-ray or take-back - the server would count such help as
     * a loss anyway or would not count the game. */
    counted: boolean;
    /** While a counted game runs the coach and the take-back are locked; they open again once it ends. */
    helpLocked: boolean;
    /** A pause is given only by a friendly bot game: in a ladder or tournament game it would let one think without a
     * clock. */
    canPause: boolean;
    /** Every bot game may be cancelled until the player's own first move (owner decision of 08.12.2026, task 44.7) -
     * casual, ladder and tournament alike; the server ends a ladder or tournament game's session and refuses once the
     * player has moved. */
    canAbort: boolean;
}

export function botGameControls(state: BotGameState): BotGameControls {
    const counted = state.ladder || state.tournament;
    return {
        counted,
        helpLocked: counted && !state.over,
        canPause: state.botGame && !state.serverGame && !counted && !state.over,
        canAbort: state.awaitsFirstMove && !state.over,
    };
}
