// What a click on a square does (task 48.13, step 29): an open promotion window closes first; on the opponent's turn the
// click works on the position after the premoves (select one's own piece, set a premove, clear the premoves); on one's own
// turn and on the free board it selects a piece of the side to move, moves, or makes a quick move.

import {describe, expect, it} from 'vitest';
import {boardTakesMoves, type MoveGuardState, mayMoveNow, mayPickUp, squareClickAction, type SquareClickInput} from '../squareClick';

const board = (pieces: Record<string, 'w' | 'b'>) => (square: string) => (pieces[square] ? {color: pieces[square]} : null);
const LIVE = board({e2: 'w', g1: 'w', e7: 'b'});
const AFTER_PREMOVES = board({e4: 'w', g1: 'w', e7: 'b'});            // e2-e4 already premoved

const input = (extra: Partial<SquareClickInput>): SquareClickInput => ({
    square: 'e4', selected: null, promotionOpen: false, turn: 'w', myColor: 'white', inGame: true, freeBoard: false,
    pieceAt: LIVE, premovePieceAt: AFTER_PREMOVES, premoveSet: false, quickMove: false, ...extra,
});

describe('squareClickAction', () => {
    describe('a Fischer game (48.35): the selected king clicked onto its own rook castles', () => {
        const pieces = (map: Record<string, string>) => (square: string) =>
            (map[square] ? {color: map[square][0], type: map[square][1]} : null);
        const castlePosition = pieces({b1: 'wk', h1: 'wr', a1: 'wr', b8: 'bk', h8: 'br'});

        it('moves on one\'s own turn and premoves on the opponent\'s; the rook is not picked up', () => {
            const ours = input({chess960: true, pieceAt: castlePosition, premovePieceAt: castlePosition, selected: 'b1', square: 'h1'});
            expect(squareClickAction(ours)).toEqual({kind: 'move', from: 'b1', to: 'h1'});
            expect(squareClickAction({...ours, turn: 'b'})).toEqual({kind: 'premove', from: 'b1', to: 'h1'});
        });

        it('only in a Fischer game, only from the king, only onto a rook of its own side', () => {
            const base = {pieceAt: castlePosition, premovePieceAt: castlePosition};
            expect(squareClickAction(input({...base, selected: 'b1', square: 'h1'}))).toEqual({kind: 'select', square: 'h1'});
            expect(squareClickAction(input({...base, chess960: true, selected: 'a1', square: 'h1'})))
                .toEqual({kind: 'select', square: 'h1'});
            expect(squareClickAction(input({...base, chess960: true, inGame: false, freeBoard: true, turn: 'b', selected: 'b8', square: 'h1'})))
                .toEqual({kind: 'move', from: 'b8', to: 'h1'});
        });
    });

    it('an open promotion window closes first', () => {
        expect(squareClickAction(input({promotionOpen: true, selected: 'e2'}))).toEqual({kind: 'closePromotion'});
    });

    describe("on the opponent's turn", () => {
        const theirs = {turn: 'b' as const};

        it('selects one\'s own piece of the position after the premoves', () => {
            expect(squareClickAction(input({...theirs, square: 'e4'}))).toEqual({kind: 'select', square: 'e4'});
            expect(squareClickAction(input({...theirs, square: 'g1', selected: 'e4'}))).toEqual({kind: 'select', square: 'g1'});
        });

        it('sets a premove from the selected piece, and a click on it releases it', () => {
            expect(squareClickAction(input({...theirs, selected: 'g1', square: 'f3'})))
                .toEqual({kind: 'premove', from: 'g1', to: 'f3'});
            expect(squareClickAction(input({...theirs, selected: 'g1', square: 'g1'}))).toEqual({kind: 'deselect'});
        });

        it('an empty square with nothing selected clears the premoves, or does nothing without them', () => {
            expect(squareClickAction(input({...theirs, square: 'a5', premoveSet: true}))).toEqual({kind: 'clearPremove'});
            expect(squareClickAction(input({...theirs, square: 'a5'}))).toEqual({kind: 'none'});
        });

        it("the opponent's piece clears the premoves too; with a piece selected an empty square is a premove target", () => {
            expect(squareClickAction(input({...theirs, square: 'e7', premoveSet: true}))).toEqual({kind: 'clearPremove'});
            expect(squareClickAction(input({...theirs, square: 'a5', selected: 'g1', premoveSet: true})))
                .toEqual({kind: 'premove', from: 'g1', to: 'a5'});
        });
    });

    describe("on one's own turn", () => {
        it('selects a piece of the side to move, moves from the selected one, releases it on a second click', () => {
            expect(squareClickAction(input({square: 'e2'}))).toEqual({kind: 'select', square: 'e2'});
            expect(squareClickAction(input({selected: 'e2', square: 'e4'}))).toEqual({kind: 'move', from: 'e2', to: 'e4'});
            expect(squareClickAction(input({selected: 'e2', square: 'e2'}))).toEqual({kind: 'deselect'});
        });

        it("the opponent's piece is a target, not a selection", () => {
            expect(squareClickAction(input({selected: 'e2', square: 'e7'}))).toEqual({kind: 'move', from: 'e2', to: 'e7'});
            expect(squareClickAction(input({square: 'e7'}))).toEqual({kind: 'none'});
        });

        it('quick move: a click on a target square with nothing selected', () => {
            expect(squareClickAction(input({square: 'f3', quickMove: true}))).toEqual({kind: 'quickMove', to: 'f3'});
            expect(squareClickAction(input({square: 'f3'}))).toEqual({kind: 'none'});
        });
    });

    it('the free board moves whichever side is to move', () => {
        const free = {inGame: false, freeBoard: true, turn: 'b' as const};
        expect(squareClickAction(input({...free, square: 'e7'}))).toEqual({kind: 'select', square: 'e7'});
        expect(squareClickAction(input({...free, selected: 'e7', square: 'e5'}))).toEqual({kind: 'move', from: 'e7', to: 'e5'});
    });
});

describe('mayPickUp (step 41)', () => {
    const own = {pieceColor: 'w', live: true, opponentGame: true, myColor: 'white' as const, turn: 'b' as const};

    it("in one's own game only one's own pieces, on either turn (premoves)", () => {
        expect(mayPickUp(own)).toBe(true);
        expect(mayPickUp({...own, turn: 'w'})).toBe(true);
        expect(mayPickUp({...own, pieceColor: 'b'})).toBe(false);
    });

    it("on the free board the side to move's pieces", () => {
        const free = {...own, opponentGame: false};
        expect(mayPickUp({...free, pieceColor: 'b'})).toBe(true);
        expect(mayPickUp({...free, pieceColor: 'w'})).toBe(false);
    });

    it('nothing on a past move, a finished game or someone else\'s board', () => {
        expect(mayPickUp({...own, live: false})).toBe(false);
    });
});

describe('mayMoveNow (48.13 step 71)', () => {
    const white = {color: 'w'};

    it('moves a piece of the side to move: either side on the free board, only on the own turn in a game', () => {
        expect(mayMoveNow(white, 'w', false, 'black')).toBe(true);
        expect(mayMoveNow(white, 'w', true, 'white')).toBe(true);
        expect(mayMoveNow(white, 'w', true, 'black')).toBe(false);
    });

    it('refuses an empty square and a piece of the side not to move', () => {
        expect(mayMoveNow(undefined, 'w', false, 'white')).toBe(false);
        expect(mayMoveNow(null, 'w', false, 'white')).toBe(false);
        expect(mayMoveNow(white, 'b', false, 'white')).toBe(false);
    });
});


describe('boardTakesMoves (task 48.13, step 113)', () => {
    const ON: MoveGuardState = {
        live: true, over: false, spectating: false, botPaused: false, aborting: false, correspondence: false,
        correspondenceMayMove: false,
    };

    it('the live position of a game still on takes moves', () => {
        expect(boardTakesMoves(ON)).toBe(true);
    });

    it.each([
        ['a past move shown', {live: false}], ['a result', {over: true}], ['watching', {spectating: true}],
        ['a paused bot game', {botPaused: true}], ['a cancel on its way', {aborting: true}],
        ['a correspondence game off its turn', {correspondence: true}],
    ] as const)('not with %s', (_, change) => {
        expect(boardTakesMoves({...ON, ...change})).toBe(false);
    });

    it('a correspondence game on its turn takes moves', () => {
        expect(boardTakesMoves({...ON, correspondence: true, correspondenceMayMove: true})).toBe(true);
    });
});
