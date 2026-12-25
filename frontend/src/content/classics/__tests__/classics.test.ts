// Master games (task 14.7): the game data is correct, and every move mentioned in the texts ("33.Nxg5", "37...Rxf1+")
// matches the game move under that number - texts cannot diverge from the game.

import {readdirSync, readFileSync} from 'node:fs';
import {join} from 'node:path';
import {describe, expect, it} from 'vitest';
import {Chess} from 'chess.js';
import type {ClassicGame} from '../index';
import {CLASSIC_IDS, eraOf, firstStopPreview, loadClassic, scoreStop} from '../index';

const DIR = join(__dirname, '..');
const GAMES: ClassicGame[] = readdirSync(DIR).filter((f) => f.endsWith('.json'))
    .map((f) => JSON.parse(readFileSync(join(DIR, f), 'utf-8')) as ClassicGame);
const MOVE_REF = /(\d+)(\.\.\.|\.)(O-O-O|O-O|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?)([+#]?)/g;

function sans(game: ClassicGame): string[] {
    const chess = new Chess();
    return game.moves.map((uci) => chess.move({from: uci.slice(0, 2), to: uci.slice(2, 4), promotion: uci[4]}).san);
}

describe('master games with explanations', () => {
    it('fifty-five games', () => {
        expect(GAMES).toHaveLength(55);
        expect(new Set(GAMES.map((g) => g.id)).size).toBe(55);
    });

    for (const game of GAMES) {
        it(`${game.id}: moves, evaluations, stops, texts`, () => {
            const list = sans(game);
            expect(game.evals).toHaveLength(list.length);
            for (const key of Object.keys(game.comments)) expect(Number(key)).toBeLessThan(list.length);
            for (const stop of game.stops) {
                expect(stop.move).toBe(game.moves[stop.ply]);
                expect(scoreStop(stop, stop.move).score).toBe(100);
            }
            for (const part of ['intro', 'summary'] as const) {
                for (const language of ['en', 'uk'] as const) {
                    const text = game[part][language];
                    expect(text.length, `${part}.${language}`).toBeGreaterThan(40);
                    for (const [, number, dots, san, suffix] of text.matchAll(MOVE_REF)) {
                        const ply = (Number(number) - 1) * 2 + (dots === '...' ? 1 : 0);
                        expect(`${number}${dots}${list[ply]}`, `${part}.${language}`).toBe(`${number}${dots}${san}${suffix}`);
                    }
                }
            }
        });
    }

    it('points at a stop - as in "Guess the master\'s move"', () => {
        const stop = {ply: 0, move: 'e2e4', best_cp: 50, gap_cp: 200, lines: [['e2e4', 50], ['d2d4', 30], ['a2a3', -150]] as [string, number][]};
        expect(scoreStop(stop, 'e2e4')).toEqual({score: 100, loss: 0});
        expect(scoreStop(stop, 'd2d4')).toEqual({score: 80, loss: 20});
        expect(scoreStop(stop, 'a2a3')).toEqual({score: 46, loss: 200});
        expect(scoreStop(stop, 'h2h3')).toEqual({score: 36, loss: 250});
    });

    it('an id from the address loads only a file of this folder (CodeQL: user-controlled method call)', async () => {
        expect(await loadClassic('constructor')).toBeNull();
        expect(await loadClassic('__proto__')).toBeNull();
        expect(await loadClassic('no-such-game-1900')).toBeNull();
        expect((await loadClassic(CLASSIC_IDS[0]))?.id).toBe(CLASSIC_IDS[0]);
    });
});

describe('the collection page: parts by century, the first stop on the card (task 48.31)', () => {
    it('a game goes to its century, counted strictly; a game without a year or outside the parts to none', () => {
        expect(eraOf({year: '1851'})).toBe('century19');
        expect(eraOf({year: '1900'})).toBe('century19');
        expect(eraOf({year: '1901'})).toBe('century20');
        expect(eraOf({year: '2000'})).toBe('century20');
        expect(eraOf({year: '2001'})).toBe('century21');
        expect(eraOf({year: null})).toBeUndefined();
        expect(eraOf({year: '2101'})).toBeUndefined();
    });

    for (const game of GAMES) {
        it(`${game.id}: a part, and the card's position is the one before the first stop, from the side to move`, () => {
            expect(eraOf(game)).toBeDefined();
            const preview = firstStopPreview(game);
            expect(preview).toBeDefined();
            const position = new Chess(preview!.fen);
            expect(position.turn()).toBe(preview!.orientation === 'white' ? 'w' : 'b');
            // The master's move at the first stop is legal there: the card shows the stop's own position.
            const uci = game.stops[0].move;
            expect(() => position.move({from: uci.slice(0, 2), to: uci.slice(2, 4), promotion: uci[4]})).not.toThrow();
        });
    }

    it('a game without stops has no card position', () => {
        expect(firstStopPreview({moves: GAMES[0].moves, stops: []})).toBeUndefined();
    });
});
