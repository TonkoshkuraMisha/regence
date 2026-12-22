// The bot move's pure rules (task 48.13, step 63): which request asks for the move, and how long the board still waits
// before it plays the answer; the clock the request carries (task 39.134).

import {describe, expect, it} from 'vitest';
import {botClock, botClockTerms, botMoveDelayMs, botMoveRequest} from '../useBotGame';
import {oddsTimes} from '../../odds';
import type {CustomOpponent} from '../../../../config/archetypes';

describe('botMoveRequest', () => {
    const seen = ['p1', 'p2'];

    it('a catalog bot goes by its id', () => {
        expect(botMoveRequest('capablanca', null, 'FEN', seen))
            .toEqual({path: '/bots/move', body: {bot_id: 'capablanca', fen: 'FEN', seen_positions: seen}});
    });

    it('a custom opponent goes by its saved personality, or else by its configuration', () => {
        const config = {aggression: 3} as unknown as CustomOpponent['config'];
        const saved = {name: 'Mine', config, personalityId: 12} as CustomOpponent;
        expect(botMoveRequest('custom', saved, 'FEN', seen))
            .toEqual({path: '/bots/custom-move', body: {fen: 'FEN', personality_id: 12, seen_positions: seen}});
        const unsaved = {name: 'Mine', config} as CustomOpponent;
        expect(botMoveRequest('custom', unsaved, 'FEN', seen))
            .toEqual({path: '/bots/custom-move', body: {fen: 'FEN', config, seen_positions: seen}});
    });
});

describe('botClock (task 39.134)', () => {
    const plain = botClockTerms('none', {white: 180_000, black: 180_000}, 2);

    it("carries the bot's own starting time, the increment and its time left in ms", () => {
        expect(botClock(plain, 'black', 171_234.6)).toEqual({base_ms: 180_000, increment_ms: 2_000, bot_ms: 171_235});
        expect(botClock(botClockTerms('none', {white: 30_000, black: 30_000}, 0), 'white', -40))
            .toEqual({base_ms: 30_000, increment_ms: 0, bot_ms: 0});
    });

    it('a bot that gives a time handicap plays its own shorter clock as the whole game', () => {
        const terms = botClockTerms('time', oddsTimes('time', 'black', 180_000, 180_000), 2);
        expect(botClock(terms, 'black', 60_000)).toEqual({base_ms: 60_000, increment_ms: 2_000, bot_ms: 60_000});
        expect(botClock(terms, 'white', 180_000)?.base_ms).toBe(180_000);
    });

    it('none under the hourglass clock: the bot takes the short untimed pause', () => {
        expect(botClockTerms('hourglass', {white: 180_000, black: 180_000}, 2)).toBeNull();
        expect(botClock(null, 'black', 171_000)).toBeNull();
    });

    it('rides in the move request of either kind of bot, and stays out of it when there is none', () => {
        const clock = {base_ms: 180_000, increment_ms: 2_000, bot_ms: 90_000};
        expect(botMoveRequest('capablanca', null, 'FEN', [], clock).body).toEqual(
            {bot_id: 'capablanca', fen: 'FEN', seen_positions: [], clock});
        const config = {aggression: 3} as unknown as CustomOpponent['config'];
        expect(botMoveRequest('custom', {name: 'Mine', config} as CustomOpponent, 'FEN', [], clock).body).toEqual(
            {fen: 'FEN', config, seen_positions: [], clock});
        expect(botMoveRequest('capablanca', null, 'FEN', [], null).body).not.toHaveProperty('clock');
    });
});

describe('botMoveDelayMs', () => {
    it("waits out the named thinking time minus the request's own time", () => {
        expect(botMoveDelayMs(1000, 300)).toBe(700);
    });

    it('takes 600 ms when the server names no time, and never less than 80 ms', () => {
        expect(botMoveDelayMs(undefined, 100)).toBe(500);
        expect(botMoveDelayMs('fast', 0)).toBe(600);
        expect(botMoveDelayMs(500, 2000)).toBe(80);
    });
});
