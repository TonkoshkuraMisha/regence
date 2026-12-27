// The board's rules (rules.ts, task 48.35): which rules a position plays by, copies of a game keep its variant and
// history, and a server snapshot of a Fischer game loads with its whole move list - by its PGN's Variant header or its
// Shredder-FEN. Expected positions were read from python-chess, the server's rules.
import {describe, expect, it} from 'vitest';
import {Chess} from 'chess.js';
import {copyRules, isChess960, isShredderFen, newRules, rulesForFen, rulesFromServer, rulesLike} from '../rules';

const START_960 = 'rk5r/pppppppp/8/8/8/8/PPPPPPPP/RK5R w HAha - 0 1';
const HEADER = `[Variant "Chess960"]\n[SetUp "1"]\n[FEN "${START_960}"]`;

describe('the rules a position plays by', () => {
    it('a Shredder-FEN castling field (rook files) is a Fischer position; KQkq and "-" are not', () => {
        expect(isShredderFen(START_960)).toBe(true);
        expect(isShredderFen('rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1')).toBe(false);
        expect(isShredderFen('8/8/8/8/8/8/8/K6k w - - 0 1')).toBe(false);
        expect(isChess960(rulesForFen(START_960))).toBe(true);
        expect(rulesForFen('8/8/8/8/8/8/8/K6k w - - 0 1')).toBeInstanceOf(Chess);
    });

    it('a new position of a game keeps its variant', () => {
        const fischer = newRules(true, START_960);
        expect(isChess960(rulesLike(fischer))).toBe(true);
        expect(isChess960(rulesLike(new Chess()))).toBe(false);
    });

    it('a copy keeps the history and is independent, for both variants', () => {
        const fischer = newRules(true, START_960);
        fischer.move('O-O');
        const copy = copyRules(fischer);
        copy.move('O-O');
        expect([fischer.history(), copy.history()]).toEqual([['O-O'], ['O-O', 'O-O']]);
        expect(copy.fen()).toBe('r4rk1/pppppppp/8/8/8/8/PPPPPPPP/R4RK1 w - - 2 2');
        const standard = new Chess();
        standard.move('e4');
        const standardCopy = copyRules(standard);
        standardCopy.move('e5');
        expect([standard.history(), standardCopy.history()]).toEqual([['e4'], ['e4', 'e5']]);
    });
});

describe('a server snapshot', () => {
    it('a Fischer game loads with its moves from the PGN, whatever the caller assumed', () => {
        const game = rulesFromServer({pgn: `${HEADER}\n\n1. O-O O-O 2. a4 {[%clk 0:02:59]} *`, fen: null}, false);
        expect(game && isChess960(game)).toBe(true);
        expect(game?.history()).toEqual(['O-O', 'O-O', 'a4']);
    });

    it('a PGN that does not load falls back to the FEN, which keeps its variant; nothing loads - null', () => {
        const fromFen = rulesFromServer({pgn: `${HEADER}\n\n1. Qh5`, fen: START_960}, true);
        expect(fromFen?.fen()).toBe(START_960);
        expect(fromFen && isChess960(fromFen)).toBe(true);
        expect(rulesFromServer({pgn: '1. e4 e5', fen: null}, false)?.history()).toEqual(['e4', 'e5']);
        expect(rulesFromServer({pgn: '1. zz', fen: 'not a fen'}, false)).toBeNull();
        expect(rulesFromServer({}, false)).toBeNull();
    });
});
