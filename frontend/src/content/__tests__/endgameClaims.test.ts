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

/** What an id promises about its position: the id pattern, the promise in words, and its check on the pieces. */
const CLAIMS: { pattern: RegExp; promise: string; holds: (pieces: Piece[], match: RegExpMatchArray) => boolean }[] = [
    {
        pattern: /opposite_bishops/, promise: 'one bishop a side, on squares of opposite colours',
        holds: (pieces) => {
            const bishops = pieces.filter((piece) => piece.letter === 'B');
            return bishops.length === 2 && bishops[0].white !== bishops[1].white
                && light(bishops[0].file, bishops[0].rank) !== light(bishops[1].file, bishops[1].rank);
        },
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
    {pattern: /^kq_/, promise: 'a queen', holds: (pieces) => pieces.some((piece) => piece.letter === 'Q')},
    {pattern: /^kr_/, promise: 'a rook', holds: (pieces) => pieces.some((piece) => piece.letter === 'R')},
    {
        pattern: /^bn_/, promise: 'a bishop and a knight of one side',
        holds: (pieces) => [true, false].some((white) => ['B', 'N'].every((letter) =>
            pieces.some((piece) => piece.white === white && piece.letter === letter))),
    },
    {
        pattern: /^bb_/, promise: 'two bishops of one side',
        holds: (pieces) => [true, false].some((white) =>
            pieces.filter((piece) => piece.white === white && piece.letter === 'B').length === 2),
    },
];

describe('an endgame position keeps the promise of its id (task 39.182)', () => {
    for (const {pattern, promise, holds} of CLAIMS) {
        it(`${pattern}: ${promise}`, () => {
            const named = endgames.filter((exercise) => pattern.test(exercise.id));
            // A claim no exercise makes guards nothing: a renamed id must take its claim along.
            expect(named.length, String(pattern)).toBeGreaterThan(0);
            for (const exercise of named) {
                expect(holds(piecesOf(exercise.fen), exercise.id.match(pattern)!), `${exercise.id}: ${exercise.fen}`).toBe(true);
            }
        });
    }

    it('the opposite-coloured bishops defence: a white dark-squared bishop, a black bishop on the colour of the queening square', () => {
        const exercise = endgames.find((entry) => entry.id === 'opposite_bishops_def')!;
        const bishops = piecesOf(exercise.fen).filter((piece) => piece.letter === 'B');
        expect(bishops.map((piece) => [piece.white, light(piece.file, piece.rank)])).toEqual([[false, true], [true, false]]);
        expect(exercise.result).toBe('draw');
    });
});
