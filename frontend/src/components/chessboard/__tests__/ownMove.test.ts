// --- FILE: frontend/src/components/chessboard/__tests__/ownMove.test.ts ---
// The pure plan after the player's own move (chessboard/ownMove.ts, task 48.13 step 114): the increment, the sound, the
// coach and where the move goes, and when a promotion opens its choice window.

import {describe, expect, it} from 'vitest';

import {opensPromotionChoice, ownMovePlan, type OwnMoveState} from '../ownMove';

const FREE: OwnMoveState = {serverGame: false, correspondence: false, botGame: false, countedBotGame: false, positionOver: false};

describe('ownMovePlan', () => {
    it('the free board: the sound and the coach, the move goes nowhere', () => {
        expect(ownMovePlan(FREE)).toEqual({increment: false, sound: true, coach: true, goes: null});
    });

    it('a friendly bot game: the increment, the sound, the coach; its final move ends the game with no sound or coach', () => {
        expect(ownMovePlan({...FREE, botGame: true})).toEqual({increment: true, sound: true, coach: true, goes: null});
        expect(ownMovePlan({...FREE, botGame: true, positionOver: true}))
            .toEqual({increment: true, sound: false, coach: false, goes: 'botGameOver'});
    });

    it('a counted bot game has no coach', () => {
        expect(ownMovePlan({...FREE, botGame: true, countedBotGame: true}).coach).toBe(false);
    });

    it('a game against a person goes to the server, whose echo sounds; never the coach', () => {
        expect(ownMovePlan({...FREE, serverGame: true})).toEqual({increment: false, sound: false, coach: false, goes: 'server'});
    });

    it('a correspondence game goes to its server route; never the coach', () => {
        expect(ownMovePlan({...FREE, correspondence: true})).toEqual({increment: false, sound: true, coach: false, goes: 'correspondence'});
    });
});

describe('opensPromotionChoice', () => {
    it('only a promoting pawn with no piece chosen, not a premove', () => {
        expect(opensPromotionChoice(true, false, false)).toBe(true);
        expect(opensPromotionChoice(true, true, false)).toBe(false);
        expect(opensPromotionChoice(true, false, true)).toBe(false);
        expect(opensPromotionChoice(false, false, false)).toBe(false);
    });
});
