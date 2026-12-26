// "Is it still the same game?" for a handler that waits on the player or the server (tasks 39.68, 39.74; task 48.13,
// step 26). A handler that awaits - the resignation's confirmation, a ladder or tournament abort waiting for the server -
// holds in its closure the game from before the wait, while the game may have ended meanwhile (a flag, the bot's mate,
// the server's game_over) or another game may have begun. ask() notes the game as the last render saw it and the bot
// game's generation (useBotGame.botGameGeneration); stillOn() says whether the answer may act: the same game (PvP id,
// bot, generation) and no result yet. The live values are written on every render. The pure rule is sameGameStillOn.

import {useCallback, useRef} from 'react';
import type {BoardRules} from '../rules';
import type {BotOpponentId} from '../../../config/champions';

/** The game on the board as a render saw it. */
export interface LiveGame {
    gameId: number | null;
    activeBot: BotOpponentId | null;
    game: BoardRules;
    myColor: 'white' | 'black';
    gameOverResult: string | null;
}

/** A question asked about the game: the game then and the bot game's generation then. */
export interface GameQuestion {
    game: LiveGame;
    generation: number;
}

/** The answer may act on the game: it is the same game (PvP id, bot, bot game generation) and still has no result. */
export function sameGameStillOn(asked: GameQuestion, now: GameQuestion): boolean {
    return !now.game.gameOverResult && now.game.gameId === asked.game.gameId
        && now.game.activeBot === asked.game.activeBot && now.generation === asked.generation;
}

export interface LiveGameQuestion {
    /** Notes the game as it is now, before a wait. */
    ask: () => GameQuestion;
    /** The game as the last render saw it. */
    current: () => LiveGame;
    /** Whether an answer to the question may still act on the game. */
    stillOn: (question: GameQuestion) => boolean;
}

/** Keeps the game of the last render and the bot game's generation reader, for questions asked before a wait. */
export function useLiveGameQuestion(live: LiveGame, generation: () => number): LiveGameQuestion {
    const liveRef = useRef(live);
    liveRef.current = live;
    const ask = useCallback(() => ({game: liveRef.current, generation: generation()}), [generation]);
    const current = useCallback(() => liveRef.current, []);
    const stillOn = useCallback((question: GameQuestion) => sameGameStillOn(question, ask()), [ask]);
    return {ask, current, stillOn};
}
