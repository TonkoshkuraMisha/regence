// One side's rating change from a finished game (task 48.13, step 39): the bar shows the delta of its colour, the result
// shows the player's own line only in a rated game with both numbers known.

import {describe, expect, it} from 'vitest';
import {eventForOwnGame, eventForShownGame, ownRatingLine, sideRatingChange} from '../gameEvents';

const change = {white_delta: 8, white_new_rating: 1508, black_delta: -8, black_new_rating: 1492};

describe('sideRatingChange', () => {
    it("takes the side's delta and new rating; nothing before the result", () => {
        expect(sideRatingChange(change, 'white')).toEqual({delta: 8, rating: 1508});
        expect(sideRatingChange(change, 'black')).toEqual({delta: -8, rating: 1492});
        expect(sideRatingChange(null, 'white')).toEqual({});
    });
});

describe('ownRatingLine', () => {
    it("the player's line in a rated game", () => {
        expect(ownRatingLine(change, 'black', true)).toEqual({rating: 1492, delta: -8});
    });

    it('none in a casual game, before the result, or with a number missing', () => {
        expect(ownRatingLine(change, 'white', false)).toBeNull();
        expect(ownRatingLine(null, 'white', true)).toBeNull();
        expect(ownRatingLine({white_delta: 8}, 'white', true)).toBeNull();
    });

    it('a zero change is still a line', () => {
        expect(ownRatingLine({white_delta: 0, white_new_rating: 1500}, 'white', true)).toEqual({rating: 1500, delta: 0});
    });
});


describe('eventForShownGame (task 48.13, step 111)', () => {
    it('the own game or the watched one; an event without a game id is the board\'s', () => {
        expect(eventForShownGame({game_id: 7}, 7, null)).toBe(true);
        expect(eventForShownGame({game_id: '9'}, null, 9)).toBe(true);
        expect(eventForShownGame({game_id: 8}, 7, 9)).toBe(false);
        expect(eventForShownGame({game_id: null}, null, null)).toBe(true);
        expect(eventForShownGame(undefined, 7, null)).toBe(true);
    });
});

describe('eventForOwnGame', () => {
    it('only the own game, never without one, not a watched game', () => {
        expect(eventForOwnGame({game_id: '7'}, 7)).toBe(true);
        expect(eventForOwnGame({}, 7)).toBe(true);
        expect(eventForOwnGame({game_id: 9}, 7)).toBe(false);
        expect(eventForOwnGame({game_id: 7}, null)).toBe(false);
        expect(eventForOwnGame({}, null)).toBe(false);
    });
});
