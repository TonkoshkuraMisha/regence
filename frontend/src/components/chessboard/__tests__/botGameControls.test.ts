// --- FILE: frontend/src/components/chessboard/__tests__/botGameControls.test.ts ---
// The pure rules of what the player may do in a bot game (chessboard/botGameControls.ts, task 48.13 step 105): a counted
// game locks help while it runs, only a friendly bot game pauses, and any bot game is cancelled until the first move.

import {describe, expect, it} from 'vitest';

import {botGameControls, type BotGameState} from '../botGameControls';

const FRIENDLY: BotGameState = {
    botGame: true, serverGame: false, ladder: false, tournament: false, over: false, awaitsFirstMove: false,
};

describe('botGameControls', () => {
    it('a friendly bot game in progress: pause, no lock, no cancel after the first move', () => {
        expect(botGameControls(FRIENDLY)).toEqual({counted: false, helpLocked: false, canPause: true, canAbort: false});
    });

    it.each([['ladder', {ladder: true}], ['tournament', {tournament: true}]])(
        'a %s game is counted: help locked and no pause while it runs, both lifted once it ends', (_, kind) => {
            const running = botGameControls({...FRIENDLY, ...kind});
            expect(running).toMatchObject({counted: true, helpLocked: true, canPause: false});
            expect(botGameControls({...FRIENDLY, ...kind, over: true})).toMatchObject({counted: true, helpLocked: false});
        });

    it('any bot game is cancelled until the player moves, counted ones too, never after the result', () => {
        expect(botGameControls({...FRIENDLY, awaitsFirstMove: true}).canAbort).toBe(true);
        expect(botGameControls({...FRIENDLY, ladder: true, awaitsFirstMove: true}).canAbort).toBe(true);
        expect(botGameControls({...FRIENDLY, awaitsFirstMove: true, over: true}).canAbort).toBe(false);
    });

    it('no pause without a bot, in a server game or after the result', () => {
        expect(botGameControls({...FRIENDLY, botGame: false}).canPause).toBe(false);
        expect(botGameControls({...FRIENDLY, serverGame: true}).canPause).toBe(false);
        expect(botGameControls({...FRIENDLY, over: true}).canPause).toBe(false);
    });
});
