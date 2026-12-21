// The bot move's pure rules (task 48.13, step 63): which request asks for the move, and how long the board still waits
// before it plays the answer.

import {describe, expect, it} from 'vitest';
import {botMoveDelayMs, botMoveRequest} from '../useBotGame';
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
