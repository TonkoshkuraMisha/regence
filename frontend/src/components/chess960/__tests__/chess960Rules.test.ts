// The client's 960 rules (chess960Rules.ts, task 48.35) against python-chess, the library the server judges 960 moves
// with: on every position of the reference games (chess960Vectors.json, scripts/dev/make_chess960_vectors.py) the class
// must give the same legal moves in the server's notation, the same SAN for the move played, the same Shredder-FEN after
// it and the same check / mate / stalemate. Then the parts of the interface the board uses: a click of the king on its
// castling square, undo, history, PGN in and out, the game-over checks.
import {describe, expect, it} from 'vitest';
import vectors from './chess960Vectors.json';
import {Chess960, STANDARD_960_FEN} from '../chess960Rules';

type Ply = [fen: string, legal: string, move: string, san: string, state: string];
interface Game { number: number; plies: Ply[]; end: string }
const GAMES = (vectors as unknown as {games: Game[]}).games;

describe('the 960 rules agree with python-chess on the reference games', () => {
    it('covers castling: many positions offer it, and it is played', () => {
        const plies = GAMES.flatMap((game) => game.plies);
        expect(plies.length).toBeGreaterThan(1000);
        expect(plies.filter((ply) => ply[3].startsWith('O-O')).length).toBeGreaterThan(50);
    });

    it.each(GAMES.map((game) => [game.number, game] as const))('setup %i, move by move', (_number, game) => {
        const rules = new Chess960(game.plies[0][0]);
        game.plies.forEach(([fen, legal, uci, san, state], index) => {
            const where = `ply ${index + 1} of setup ${game.number}`;
            expect(rules.fen(), where).toBe(fen);
            expect(rules.moves({verbose: true}).map((move) => move.lan).sort().join(' '), where).toBe(legal);
            expect(rules.move(uci).san, where).toBe(san);
            expect([rules.isCheckmate() ? '#' : rules.inCheck() ? '+' : rules.isStalemate() ? '=' : ''], where)
                .toEqual([state]);
        });
        expect(rules.fen()).toBe(game.end);
        // The whole game back to its start, and forward again through its own PGN.
        const pgn = rules.pgn();
        while (rules.undo()) { /* back to the start */ }
        expect(rules.fen()).toBe(game.plies[0][0]);
        const again = new Chess960();
        again.loadPgn(pgn);
        expect(again.fen()).toBe(game.end);
        expect(again.history()).toEqual(game.plies.map((ply) => ply[3]));
    });
});

describe('what the board needs from the 960 rules', () => {
    // Setup 0 (BBQNNRKR) after both sides cleared the f-file rook's path: white may castle with the f1 rook (a-side).
    const KING_G1 = 'bbqnnrkr/pppppppp/8/8/8/8/PPPPPPPP/BBQNNRKR w HFhf - 0 1';

    // Each expected FEN and SAN below was read from python-chess for the same position.
    it('castles by the king taking its rook and by the king onto its castling square', () => {
        const rules = new Chess960('1r4kr/8/8/8/8/8/8/1R4KR w HBhb - 0 1');
        const castles = rules.moves({verbose: true}).filter((move) => move.castle);
        expect(castles.map((move) => [move.lan, move.san, move.castle?.kingTo, move.castle?.rookTo])).toEqual([
            ['g1h1', 'O-O', 'g1', 'f1'], ['g1b1', 'O-O-O', 'c1', 'd1']]);
        const byTarget = new Chess960(rules.fen());
        expect(byTarget.move({from: 'g1', to: 'c1'}).san).toBe('O-O-O');
        expect(byTarget.fen()).toBe('1r4kr/8/8/8/8/8/8/2KR3R b hb - 1 1');
        expect(byTarget.get('c1')).toEqual({type: 'k', color: 'w'});
        // The king already on g1 castling with the h1 rook moves only the rook; a plain king move wins over a target.
        expect(new Chess960(rules.fen()).move('O-O').after).toBe('1r4kr/8/8/8/8/8/8/1R3RK1 b hb - 1 1');
        expect(new Chess960(rules.fen()).move({from: 'g1', to: 'f1'}).flags).not.toMatch(/[kq]/);
    });

    it('refuses castling through check, out of check and onto an attacked square', () => {
        // A black rook on d8 attacks d1, which the king crosses castling a-side from f1.
        const through = new Chess960('3r2k1/8/8/8/8/8/8/R4K2 w A - 0 1');
        expect(through.moves({verbose: true}).some((move) => move.castle)).toBe(false);
        expect(() => through.move('O-O-O')).toThrow();
        // In check: no castling at all.
        expect(new Chess960('5rk1/8/8/8/8/8/8/R4K1R w HA - 0 1').moves({verbose: true}).some((move) => move.castle)).toBe(false);
        // The king already on its castling square g1, in check along the rank: castling would put the rook between, and
        // it is still refused (no square to cross, so only the in-check rule refuses it).
        expect(new Chess960('6k1/8/8/8/8/8/8/r5KR w H - 0 1').moves({verbose: true}).some((move) => move.castle)).toBe(false);
        // A bishop on c5 attacks g1, the king's target castling h-side from e1.
        expect(new Chess960('6k1/8/8/2b5/8/8/8/4K2R w H - 0 1').moves({verbose: true}).some((move) => move.castle)).toBe(false);
    });

    it('keeps the rights a move leaves, in Shredder-FEN', () => {
        const start = '1r4kr/8/8/8/8/8/8/1R4KR w HBhb - 0 1';
        const castling = (san: string) => {
            const rules = new Chess960(start);
            rules.move(san);
            return rules.fen().split(' ')[2];
        };
        expect(castling('Rh2')).toBe('Bhb');        // the h-side rook moved: only the b-file rook may castle
        expect(castling('Kf1')).toBe('hb');         // the king moved: white may not castle at all
        expect(castling('Rxb8+')).toBe('Hh');       // the b1 rook took the b8 rook: both b-file rights are gone
        expect(() => new Chess960(KING_G1).move('O-O')).toThrow();   // f1 and h1 rooks boxed in by the f1 rook itself
        expect(new Chess960(KING_G1).fen()).toBe(KING_G1);           // a refused move changes nothing
    });

    it('starts at the standard setup in Shredder-FEN and resets to its start', () => {
        const rules = new Chess960();
        expect(rules.fen()).toBe(STANDARD_960_FEN);
        rules.move('e4');
        rules.reset();
        expect(rules.fen()).toBe(STANDARD_960_FEN);
        expect(new Chess960('rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1').fen()).toBe(STANDARD_960_FEN);
    });

    it('answers the game-over checks the board asks', () => {
        const mate = new Chess960('6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1');
        expect(mate.move('Ra8').san).toBe('Ra8#');
        expect([mate.isCheckmate(), mate.isGameOver(), mate.isDraw()]).toEqual([true, true, false]);
        const stalemate = new Chess960('7k/5Q2/6K1/8/8/8/8/8 b - - 0 1');
        expect([stalemate.isStalemate(), stalemate.isDraw()]).toEqual([true, true]);
        const repeat = new Chess960('4k3/8/8/8/8/8/8/4K2N w - - 0 1');
        for (const san of ['Ng3', 'Kd7', 'Nh1', 'Ke8', 'Ng3', 'Kd7', 'Nh1', 'Ke8']) repeat.move(san);
        expect(repeat.isThreefoldRepetition()).toBe(true);
    });
});

describe('a PGN as the server writes it', () => {
    it('header values with brackets and braces, clock comments and a result are read past', () => {
        const rules = new Chess960();
        rules.loadPgn([
            '[Event "x] {y}"]', '[White "a[b]"]', '[Variant "Chess960"]', '[SetUp "1"]',
            '[FEN "rk5r/pppppppp/8/8/8/8/PPPPPPPP/RK5R w HAha - 0 1"]', '',
            '1. O-O { [%clk 0:03:00] } a6 { [%clk 0:02:59] } 2. a4 *',
        ].join('\n'));
        expect(rules.history()).toEqual(['O-O', 'a6', 'a4']);
        expect(rules.fen()).toBe('rk5r/1ppppppp/p7/8/P7/8/1PPPPPPP/R4RK1 b ha - 0 2');
    });
});
