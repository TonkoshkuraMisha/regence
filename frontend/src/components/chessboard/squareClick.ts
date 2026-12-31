// What a click on a square does (task 48.13, step 29). On the opponent's turn in one's own game a click works on the
// position after the premoves: it selects one's own piece, sets a premove from the selected piece, or, on an empty square
// with nothing selected, clears the premoves. On one's own turn (or on the free board) it selects a piece of the side to
// move, makes a move from the selected piece, or - with "quick move" on (task 18.4) - makes the only move to that square.
// A click on the selected piece releases it; any click closes an open promotion window first. In a Fischer game
// (task 48.35) the selected king clicked onto one of its own rooks castles (or premoves castling) instead of picking the
// rook up: that is how a 960 castling move is written. The board guards the rest
// (a shown past move, a finished or paused game, the tap's echo click) before asking; it carries out the answer.
// Which pieces the player may pick up to drag (and that show the grab cursor) is mayPickUp (step 41).
// Whether the board takes moves at all - the guard before every click, drop and premove's turn - is boardTakesMoves
// (step 113).

import {colorLetter, letterColor} from './boardUtils';

/** The colour (and kind) of a piece on a square ('w' / 'b'); null or undefined - an empty square. */
type PieceAt = (square: string) => { color: string; type?: string } | null | undefined;

export type SquareClick =
    | { kind: 'closePromotion' }
    | { kind: 'select'; square: string }
    | { kind: 'deselect' }
    | { kind: 'premove'; from: string; to: string }
    | { kind: 'clearPremove' }
    | { kind: 'move'; from: string; to: string }
    | { kind: 'quickMove'; to: string }
    | { kind: 'none' };

export interface SquareClickInput {
    square: string;
    selected: string | null;
    promotionOpen: boolean;
    /** The side to move in the live position. */
    turn: 'w' | 'b';
    myColor: 'white' | 'black';
    /** The player is in a game (PvP, a bot or watching): the opponent's turn then means premoves. */
    inGame: boolean;
    /** The free board (no PvP and no bot game): either side's pieces move. */
    freeBoard: boolean;
    pieceAt: PieceAt;
    /** The position after the set premoves. */
    premovePieceAt: PieceAt;
    premoveSet: boolean;
    quickMove: boolean;
    /** A Fischer Random game: the king clicked onto its own rook castles. */
    chess960?: boolean;
}

export interface PickUpInput {
    pieceColor: string;
    /** The live position is shown (not a past move), the game is not over, and the player is not watching someone's game. */
    live: boolean;
    /** One's own game with an opponent: only one's own pieces; on the free board the side to move. */
    opponentGame: boolean;
    myColor: 'white' | 'black';
    turn: 'w' | 'b';
}

/**
 * A piece the player may move now (task 48.13, step 71, from the board's executeMove): one of the side to move, and in a
 * game (one's own against a person or a bot) only on the player's own turn - the free board moves either side. A premove
 * does not come here before its turn: usePremoves plays it when the turn has come.
 */
/** The board's state the move guard reads. */
export interface MoveGuardState {
    /** The live position is shown, not a past move (viewIndex -1). */
    live: boolean;
    over: boolean;
    spectating: boolean;
    botPaused: boolean;
    /** A cancel of the game is on its way. */
    aborting: boolean;
    /** A correspondence game is on the board, and whether the player may move in it now (its own turn, no action on its
     * way). */
    correspondence: boolean;
    correspondenceMayMove: boolean;
}

/**
 * Whether the board takes moves (a click, a drop, a premove's turn): only on the live position of a game still on, not
 * while watching someone else's game, with the bot game paused or a cancel on its way, and in a correspondence game only
 * when the player may move in it.
 */
export function boardTakesMoves(s: MoveGuardState): boolean {
    return s.live && !s.over && !s.spectating && !s.botPaused && !s.aborting && (!s.correspondence || s.correspondenceMayMove);
}

export function mayMoveNow(
    piece: { color: string } | null | undefined, turn: 'w' | 'b', inGame: boolean, myColor: 'white' | 'black',
): boolean {
    return piece != null && piece.color === turn && (!inGame || letterColor(turn) === myColor);
}

/** A piece the player may pick up: on the live position of their own game - their own (premoves too), on the free board the side to move's. */
export function mayPickUp(p: PickUpInput): boolean {
    if (!p.live) return false;
    return p.pieceColor === (p.opponentGame ? colorLetter(p.myColor) : p.turn);
}

/** The selected piece is a king and the clicked square holds a rook of the same side: Fischer castling. */
function castlesOnto(pieceAt: PieceAt, selected: string | null, square: string): boolean {
    if (!selected) return false;
    const king = pieceAt(selected);
    const rook = pieceAt(square);
    return king?.type === 'k' && rook?.type === 'r' && rook.color === king.color;
}

export function squareClickAction(input: SquareClickInput): SquareClick {
    const {square, selected, turn, myColor} = input;
    if (input.promotionOpen) return {kind: 'closePromotion'};
    const sideToMove = letterColor(turn);
    if (input.inGame && sideToMove !== myColor) {
        const mine = colorLetter(myColor);
        if (selected === square) return {kind: 'deselect'};
        if (input.chess960 && selected && castlesOnto(input.premovePieceAt, selected, square)) {
            return {kind: 'premove', from: selected, to: square};
        }
        if (input.premovePieceAt(square)?.color === mine) return {kind: 'select', square};
        if (selected) return {kind: 'premove', from: selected, to: square};
        return input.premoveSet ? {kind: 'clearPremove'} : {kind: 'none'};
    }
    const mayMove = input.freeBoard || sideToMove === myColor;
    if (selected === square) return {kind: 'deselect'};
    if (input.chess960 && selected && mayMove && castlesOnto(input.pieceAt, selected, square)) {
        return {kind: 'move', from: selected, to: square};
    }
    if (input.pieceAt(square)?.color === turn && mayMove) return {kind: 'select', square};
    if (selected) return {kind: 'move', from: selected, to: square};
    return input.quickMove && mayMove ? {kind: 'quickMove', to: square} : {kind: 'none'};
}
