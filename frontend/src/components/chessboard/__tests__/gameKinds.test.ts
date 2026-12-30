// Pure rules of which game is on the board (chessboard/gameKinds.ts, task 48.13 step 108): each kind on its own.
import {describe, expect, it} from 'vitest';

import type {CorrespondenceGame} from '../../../services/correspondence';
import {gameKinds, gameProgress, type GameOnBoardState} from '../gameKinds';

const FREE: GameOnBoardState = {
    gameId: null, activeBot: null, spectatingGameId: null, inCorrespondence: false, correspondenceView: null,
    correspondenceBusy: false,
};

function view(over: Partial<CorrespondenceGame>): CorrespondenceGame {
    return {my_color: 'white', my_turn: true, status: 'active', ...over} as CorrespondenceGame;
}

function both(state: GameOnBoardState, finished = false) {
    const kinds = gameKinds(state);
    return {...kinds, ...gameProgress(state, kinds, finished)};
}

describe('gameKinds', () => {
    it('the free board is no game at all', () => {
        expect(both(FREE)).toEqual({
            correspondencePlayer: false, correspondenceOver: false, correspondenceMayMove: false, liveOpponentGame: false,
            opponentGame: false, gameOnBoard: false, isLivePvp: false, liveGame: false, gameRunning: false,
            boardBusy: false, botGameLive: false,
        });
    });

    it('a game against a human is live, a game between humans, and keeps the board after its end', () => {
        const state = {...FREE, gameId: 7};
        expect(both(state)).toMatchObject({liveOpponentGame: true, isLivePvp: true, liveGame: true, gameRunning: true,
            boardBusy: true, botGameLive: false});
        expect(both(state, true)).toMatchObject({liveGame: false, gameRunning: false, boardBusy: true});
    });

    it('a bot game is live but not between humans, and frees the board at its end', () => {
        const state: GameOnBoardState = {...FREE, activeBot: 'custom'};
        expect(both(state)).toMatchObject({liveOpponentGame: true, isLivePvp: false, botGameLive: true, boardBusy: true});
        expect(both(state, true)).toMatchObject({botGameLive: false, boardBusy: false, liveGame: false});
    });

    it('a watched game runs and is between humans, but is no own game', () => {
        expect(both({...FREE, spectatingGameId: 9})).toMatchObject({gameOnBoard: true, isLivePvp: true, gameRunning: true,
            opponentGame: false, liveGame: false, boardBusy: false});
    });

    it('a correspondence game: its player before the first answer, a move only on the own turn while idle', () => {
        const waiting = {...FREE, inCorrespondence: true};
        expect(both(waiting)).toMatchObject({correspondencePlayer: true, opponentGame: true, correspondenceMayMove: false});
        const mine = {...waiting, correspondenceView: view({})};
        expect(both(mine)).toMatchObject({correspondenceMayMove: true, gameRunning: true, liveOpponentGame: false});
        expect(both({...mine, correspondenceBusy: true}).correspondenceMayMove).toBe(false);
        expect(both({...mine, correspondenceView: view({my_turn: false})}).correspondenceMayMove).toBe(false);
        expect(both({...mine, correspondenceView: view({status: 'finished'})})).toMatchObject({correspondenceOver: true,
            gameRunning: false, correspondenceMayMove: false});
    });

    it('a correspondence game only watched is a game on the board, not an own one', () => {
        expect(both({...FREE, inCorrespondence: true, correspondenceView: view({my_color: null})})).toMatchObject({
            correspondencePlayer: false, opponentGame: false, gameOnBoard: true, gameRunning: false});
    });
});
