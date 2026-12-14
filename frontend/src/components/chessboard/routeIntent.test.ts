// What another page asks the board to do on arrival (chessboard/routeIntent.ts, task 48.13 step 9).
import {describe, expect, it} from 'vitest';
import {boardRouteIntent, startsBotGame} from './routeIntent';

describe('boardRouteIntent', () => {
    it('no state, or not an object, is no intent', () => {
        expect(boardRouteIntent(null)).toEqual({});
        expect(boardRouteIntent(undefined)).toEqual({});
        expect(boardRouteIntent('spectate')).toEqual({});
    });

    it('the state object is read as it is', () => {
        expect(boardRouteIntent({spectate: 42}).spectate).toBe(42);
        expect(boardRouteIntent({analyzeFen: '8/8/8/8/8/8/8/K6k w - - 0 1'}).analyzeFen).toContain('K6k');
    });

    it('a tournament, master or first game starts a bot game of its own; the rest do not', () => {
        expect(startsBotGame(boardRouteIntent({firstGame: {rating: 800}}))).toBe(true);
        expect(startsBotGame(boardRouteIntent({guestGame: {}}))).toBe(true);
        expect(startsBotGame(boardRouteIntent({tournamentGame: {}}))).toBe(true);
        expect(startsBotGame(boardRouteIntent({spectate: 1, challenge: 'Ann'}))).toBe(false);
        expect(startsBotGame(boardRouteIntent(null))).toBe(false);
    });
});
