// The endgame trainer's positions say what their ids promise (task 39.182). An id names the ending it teaches, and its
// title and the course module it closes say the same: opposite_bishops_def follows the opposite-coloured bishops lesson
// (content/supercourse.ts). Its position had bishops of one colour from 16.11 to 25.12.2026. Each claim here reads an
// id and checks the position of content/endgames.json, so a position copied wrong fails the build.

import {describe, expect, it} from 'vitest';
import endgames from '../endgames.json';

/** A piece of a position: its letter (upper case for White), its file and rank from 0 (a1 is 0, 0). */
interface Piece { letter: string; white: boolean; file: number; rank: number }

/** The pieces of a FEN's board part. */
function piecesOf(fen: string): Piece[] {
    return fen.split(' ')[0].split('/').flatMap((row, index) => {
        const pieces: Piece[] = [];
        let file = 0;
        for (const char of row) {
            if (/\d/.test(char)) {
                file += Number(char);
                continue;
            }
            pieces.push({letter: char.toUpperCase(), white: char === char.toUpperCase(), file, rank: 7 - index});
            file += 1;
        }
        return pieces;
    });
}

/** Whether a square is a light one: a1 is dark. */
const light = (file: number, rank: number) => (file + rank) % 2 === 1;
const FILES = 'abcdefgh';

/** One bishop a side, and whether the two stand on squares of one colour; null when the sides do not have a bishop each. */
function bishopsOfOneColour(pieces: Piece[]): boolean | null {
    const bishops = pieces.filter((piece) => piece.letter === 'B');
    if (bishops.length !== 2 || bishops[0].white === bishops[1].white) return null;
    return light(bishops[0].file, bishops[0].rank) === light(bishops[1].file, bishops[1].rank);
}

/** The pieces of one letter on the player's side (playerWhite: the exercise's side is White). */
const own = (pieces: Piece[], letter: string, playerWhite: boolean) =>
    pieces.filter((piece) => piece.letter === letter && piece.white === playerWhite);

/** What an id promises about its position: the id pattern, the promise in words, and its check on the pieces. */
const CLAIMS: {
    pattern: RegExp; promise: string; holds: (pieces: Piece[], match: RegExpMatchArray, playerWhite: boolean) => boolean;
}[] = [
    {
        pattern: /opposite_bishops/, promise: 'one bishop a side, on squares of opposite colours',
        holds: (pieces) => bishopsOfOneColour(pieces) === false,
    },
    {
        // Centurini's position is the bishop ending with bishops of one colour: the one the stronger side wins.
        pattern: /^centurini$/, promise: 'one bishop a side, on squares of one colour',
        holds: (pieces) => bishopsOfOneColour(pieces) === true,
    },
    {
        // The other bishop endings of one colour (task 53.5): Centurini's material, a cut-off king and a king in front.
        pattern: /^same_bishops_/, promise: 'one bishop a side, on squares of one colour',
        holds: (pieces) => bishopsOfOneColour(pieces) === true,
    },
    {
        pattern: /wrong_bishop/, promise: "a rook's pawn whose queening square the bishop does not cover",
        holds: (pieces) => {
            const [pawn, bishop] = ['P', 'B'].map((letter) => pieces.filter((piece) => piece.letter === letter));
            if (pawn.length !== 1 || bishop.length !== 1 || ![0, 7].includes(pawn[0].file)) return false;
            return light(pawn[0].file, pawn[0].white ? 7 : 0) !== light(bishop[0].file, bishop[0].rank);
        },
    },
    {
        pattern: /rook_pawn|_a_pawn/, promise: "every pawn a rook's pawn",
        holds: (pieces) => pieces.some((piece) => piece.letter === 'P')
            && pieces.filter((piece) => piece.letter === 'P').every((piece) => [0, 7].includes(piece.file)),
    },
    {
        pattern: /q_vs_([a-h])_pawn/, promise: 'the pawn on the file the id names',
        holds: (pieces, match) => {
            const pawns = pieces.filter((piece) => piece.letter === 'P');
            return pawns.length === 1 && FILES[pawns[0].file] === match[1];
        },
    },
    {pattern: /^kq_/, promise: "a queen on the player's side", holds: (pieces, _, white) => own(pieces, 'Q', white).length === 1},
    {pattern: /^kr_/, promise: "a rook on the player's side", holds: (pieces, _, white) => own(pieces, 'R', white).length === 1},
    {
        pattern: /^bn_/, promise: "a bishop and a knight on the player's side",
        holds: (pieces, _, white) => own(pieces, 'B', white).length === 1 && own(pieces, 'N', white).length === 1,
    },
    {
        // Bishops of one colour cannot mate: the two bishops' mate needs one of each.
        pattern: /^bb_/, promise: "two bishops on the player's side, on squares of opposite colours",
        holds: (pieces, _, white) => {
            const bishops = own(pieces, 'B', white);
            return bishops.length === 2 && light(bishops[0].file, bishops[0].rank) !== light(bishops[1].file, bishops[1].rank);
        },
    },
];

describe('an endgame position keeps the promise of its id (task 39.182)', () => {
    for (const {pattern, promise, holds} of CLAIMS) {
        it(`${pattern}: ${promise}`, () => {
            const named = endgames.filter((exercise) => pattern.test(exercise.id));
            // A claim no exercise makes guards nothing: a renamed id must take its claim along.
            expect(named.length, String(pattern)).toBeGreaterThan(0);
            for (const exercise of named) {
                expect(holds(piecesOf(exercise.fen), exercise.id.match(pattern)!, exercise.side === 'white'),
                    `${exercise.id}: ${exercise.fen}`).toBe(true);
            }
        });
    }

    it('the opposite-coloured bishops defence: the defender\'s bishop has the colour of the queening square, the attacker\'s the other', () => {
        const exercise = endgames.find((entry) => entry.id === 'opposite_bishops_def')!;
        const pieces = piecesOf(exercise.fen);
        const [pawn] = pieces.filter((piece) => piece.letter === 'P');
        const [black] = own(pieces, 'B', false);
        const [white] = own(pieces, 'B', true);
        // A White pawn queens on the eighth rank (index 7); Black defends.
        expect([pawn.white, exercise.side]).toEqual([true, 'black']);
        expect(light(black.file, black.rank)).toBe(light(pawn.file, 7));
        expect(light(white.file, white.rank)).toBe(!light(pawn.file, 7));
        expect(exercise.result).toBe('draw');
    });
});
