// When berserk is still offered (task 33.3; 48.13 step 35): before one's own first move, as the server's moves_made_by
// counts it (src/services/game_state.py) - also in a game from a position that Black starts (task 42.1).

import {describe, expect, it} from 'vitest';
import {canBerserkNow, movesMadeBy} from '../berserk';

describe('movesMadeBy', () => {
    it('an ordinary game: White starts', () => {
        expect(movesMadeBy(0, 'w', 'white')).toBe(0);
        expect(movesMadeBy(1, 'b', 'white')).toBe(1);
        expect(movesMadeBy(1, 'b', 'black')).toBe(0);
        expect(movesMadeBy(2, 'w', 'black')).toBe(1);
        expect(movesMadeBy(5, 'b', 'white')).toBe(3);
        expect(movesMadeBy(5, 'b', 'black')).toBe(2);
    });

    it('a game from a position that Black starts', () => {
        expect(movesMadeBy(0, 'b', 'black')).toBe(0);
        expect(movesMadeBy(1, 'w', 'black')).toBe(1);
        expect(movesMadeBy(1, 'w', 'white')).toBe(0);
        expect(movesMadeBy(2, 'b', 'white')).toBe(1);
    });
});

describe('canBerserkNow', () => {
    const open = {ownPvpGame: true, allowed: true, finished: false, taken: false, plies: 0, turn: 'w' as const, myColor: 'white' as const};

    it('White before the first move, Black up to White\'s first move', () => {
        expect(canBerserkNow(open)).toBe(true);
        expect(canBerserkNow({...open, plies: 1, turn: 'b'})).toBe(false);
        expect(canBerserkNow({...open, plies: 1, turn: 'b', myColor: 'black'})).toBe(true);
        expect(canBerserkNow({...open, plies: 2, turn: 'w', myColor: 'black'})).toBe(false);
    });

    it('in a game Black starts, White may still take it after Black\'s first move', () => {
        expect(canBerserkNow({...open, plies: 1, turn: 'w'})).toBe(true);
        expect(canBerserkNow({...open, plies: 1, turn: 'w', myColor: 'black'})).toBe(false);
    });

    it('never outside an arena game that allows it, after the end or a second time', () => {
        expect(canBerserkNow({...open, ownPvpGame: false})).toBe(false);
        expect(canBerserkNow({...open, allowed: false})).toBe(false);
        expect(canBerserkNow({...open, finished: true})).toBe(false);
        expect(canBerserkNow({...open, taken: true})).toBe(false);
    });
});
