// Pure rules of which game is on the board (task 48.13, step 108; moved out of Chessboard.tsx unchanged). A live game
// with an opponent who moves is one's own against a human or a bot; with a correspondence game one plays (until the
// server's first answer the board counts the player as its participant) it makes the games against an opponent; any
// game at all adds one being watched and a correspondence game only watched. Then, with the result known: the own live
// game still going, any game running (watched, own live, own correspondence not finished), the board taken (one's own
// game against a human until "To the lobby", or a bot game in progress) and a bot game in progress. Data comes from the
// board's own state (Chessboard.tsx) and the correspondence game's view (hooks/useCorrespondenceGame.ts).
import type {BotOpponentId} from '../../config/champions';
import type {CorrespondenceGame} from '../../services/correspondence';

/** What the board knows about the game on it, before its result. */
export interface GameOnBoardState {
    gameId: number | null;
    activeBot: BotOpponentId | null;
    spectatingGameId: number | null;
    inCorrespondence: boolean;
    correspondenceView: CorrespondenceGame | null;
    correspondenceBusy: boolean;
}

export interface GameKinds {
    /** One plays the correspondence game on the board (or its view has not come yet). */
    correspondencePlayer: boolean;
    correspondenceOver: boolean;
    /** The correspondence board takes a move: the game is active, it is the player's turn, no action is on its way. */
    correspondenceMayMove: boolean;
    /** A live game with an opponent who moves - the clock and premoves are theirs alone. */
    liveOpponentGame: boolean;
    /** Any own game against an opponent: live or correspondence. */
    opponentGame: boolean;
    /** Any game at all: own, watched, or a correspondence game. Not the free board. */
    gameOnBoard: boolean;
    /** A game between humans, one's own or watched (berserk marks belong to it). */
    isLivePvp: boolean;
}

export function gameKinds(state: GameOnBoardState): GameKinds {
    const {gameId, activeBot, spectatingGameId, inCorrespondence, correspondenceView: view} = state;
    const correspondencePlayer = inCorrespondence && view?.my_color !== null;
    const liveOpponentGame = Boolean(gameId || activeBot);
    const opponentGame = liveOpponentGame || correspondencePlayer;
    return {
        correspondencePlayer,
        correspondenceOver: view?.status === 'finished',
        correspondenceMayMove: Boolean(view && view.status === 'active' && view.my_turn && !state.correspondenceBusy),
        liveOpponentGame,
        opponentGame,
        gameOnBoard: opponentGame || Boolean(spectatingGameId) || inCorrespondence,
        isLivePvp: Boolean(gameId || spectatingGameId),
    };
}

export interface GameProgress {
    /** One's own live game (against a human or a bot) still going; not a watched one. */
    liveGame: boolean;
    /** Any game running: a watched one, one's own live game, one's own correspondence game not finished. */
    gameRunning: boolean;
    /** The board is taken: one's own game against a human (finished or not) or a bot game in progress. */
    boardBusy: boolean;
    /** A bot game in progress (not a game against a human). */
    botGameLive: boolean;
}

export function gameProgress(state: GameOnBoardState, kinds: GameKinds, finished: boolean): GameProgress {
    const {gameId, activeBot, spectatingGameId} = state;
    return {
        liveGame: kinds.liveOpponentGame && !finished && !spectatingGameId,
        gameRunning: Boolean(spectatingGameId) || (kinds.liveOpponentGame && !finished)
            || (kinds.correspondencePlayer && !kinds.correspondenceOver),
        boardBusy: Boolean(gameId) || (Boolean(activeBot) && !finished),
        botGameLive: Boolean(activeBot) && !gameId && !finished,
    };
}
