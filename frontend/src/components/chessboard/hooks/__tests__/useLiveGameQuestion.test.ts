// "Is it still the same game?" (task 48.13, step 26; tasks 39.68, 39.74): an answer acts only on the same PvP game, bot and
// bot game generation, and only while there is no result; the hook reads the game of the last render, not of the
// handler's closure.

import {renderHook} from '@testing-library/react';
import {Chess} from 'chess.js';
import {describe, expect, it} from 'vitest';
import type {BotOpponentId} from '../../../../config/champions';
import {sameGameStillOn, useLiveGameQuestion, type GameQuestion, type LiveGame} from '../useLiveGameQuestion';

const BOT = 'morphy' as BotOpponentId;
const OTHER_BOT = 'tal' as BotOpponentId;
const live = (extra: Partial<LiveGame> = {}): LiveGame =>
    ({gameId: null, activeBot: BOT, game: new Chess(), myColor: 'white', gameOverResult: null, ...extra});
const question = (game: LiveGame, generation = 1): GameQuestion => ({game, generation});

describe('sameGameStillOn', () => {
    const asked = question(live());

    it('the same game without a result: the answer acts', () => {
        expect(sameGameStillOn(asked, question(live()))).toBe(true);
    });

    it('a result, another bot, another bot game or a PvP game started meanwhile: it does not', () => {
        expect(sameGameStillOn(asked, question(live({gameOverResult: '1-0'})))).toBe(false);
        expect(sameGameStillOn(asked, question(live({activeBot: OTHER_BOT})))).toBe(false);
        expect(sameGameStillOn(asked, question(live(), 2))).toBe(false);
        expect(sameGameStillOn(asked, question(live({gameId: 12, activeBot: null})))).toBe(false);
    });

    it('a PvP game is told apart by its id', () => {
        const pvp = question(live({gameId: 12, activeBot: null}));
        expect(sameGameStillOn(pvp, question(live({gameId: 12, activeBot: null})))).toBe(true);
        expect(sameGameStillOn(pvp, question(live({gameId: 13, activeBot: null})))).toBe(false);
    });
});

describe('useLiveGameQuestion', () => {
    it('answers by the game of the last render, not of the moment of asking', () => {
        let generation = 1;
        const {result, rerender} = renderHook((props: LiveGame) => useLiveGameQuestion(props, () => generation),
            {initialProps: live()});
        const asked = result.current.ask();
        expect(result.current.stillOn(asked)).toBe(true);

        rerender(live({gameOverResult: '0-1'}));                 // the bot mated while the player was asked
        expect(result.current.stillOn(asked)).toBe(false);
        expect(result.current.current().gameOverResult).toBe('0-1');

        rerender(live());
        generation = 2;                                           // a new bot game began meanwhile
        expect(result.current.stillOn(asked)).toBe(false);
    });
});
