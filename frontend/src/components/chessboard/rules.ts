// --- FILE: frontend/src/components/chessboard/rules.ts ---
// The rules the main board plays by (task 48.35): ordinary chess (chess.js) or Fischer Random chess (Chess960,
// chess960/chess960Rules.ts), behind one interface - the part of chess.js the board, its hooks and its helpers use. The
// board never builds a rules object itself: a new position of the same game comes from rulesLike (same variant as the
// game it continues), a position from the server or a FEN from rulesForFen (a Shredder-FEN castling field - rook files
// instead of KQkq - is a Fischer position: the server writes every 960 position that way, game_engine.py). So a
// Fischer game is played, premoved, replayed and copied like any other, and nothing on the board branches on the
// variant except castling (the king onto its own rook) and the bot's endpoint.

import {Chess} from 'chess.js';
import type {Color, PieceSymbol, Square} from 'chess.js';
import {Chess960} from '../chess960/chess960Rules';

/** A move as the board reads it: chess.js's verbose move fields (a castling Fischer move also says where the king goes). */
export interface RulesMove {
    color: Color;
    from: Square;
    to: Square;
    piece: PieceSymbol;
    captured?: PieceSymbol;
    promotion?: PieceSymbol;
    flags: string;
    san: string;
    lan: string;
    before: string;
    after: string;
    /** A Fischer castling move only: the squares the king and the rook end on (to is the rook's square). */
    castle?: {kingTo: Square; rookFrom: Square; rookTo: Square};
}

type MoveInput = string | {from: string; to: string; promotion?: string};
type BoardSquare = {square: Square; type: PieceSymbol; color: Color} | null;

/** The rules of one game on the board: what chess.js and Chess960 both answer. */
export interface BoardRules {
    fen(): string;
    turn(): Color;
    get(square: Square): {type: PieceSymbol; color: Color} | undefined;
    board(): BoardSquare[][];
    put(piece: {type: PieceSymbol; color: Color}, square: Square): boolean;
    remove(square: Square): {type: PieceSymbol; color: Color} | undefined;
    reset(): void;
    load(fen: string): void;
    header(): Record<string, string | null>;
    moves(): string[];
    moves(options: {square: Square; verbose: true}): RulesMove[];
    moves(options: {verbose: true}): RulesMove[];
    move(move: MoveInput): RulesMove;
    undo(): RulesMove | null;
    history(): string[];
    history(options: {verbose: true}): RulesMove[];
    pgn(): string;
    loadPgn(pgn: string): void;
    inCheck(): boolean;
    isCheck(): boolean;
    isCheckmate(): boolean;
    isStalemate(): boolean;
    isDraw(): boolean;
    isGameOver(): boolean;
    isThreefoldRepetition(): boolean;
    isInsufficientMaterial(): boolean;
    isDrawByFiftyMoves(): boolean;
}

/** A Fischer Random game. */
export function isChess960(rules: BoardRules): boolean {
    return rules instanceof Chess960;
}

/** A position written with a Shredder-FEN castling field (rook files): a Fischer position, as the server writes it. */
export function isShredderFen(fen: string): boolean {
    return /[A-Ha-h]/.test(fen.trim().split(/\s+/)[2] ?? '');
}

/** New rules of the given variant at a position (the variant's start when none is given). */
export function newRules(chess960: boolean, fen?: string): BoardRules {
    if (chess960) return new Chess960(fen);
    return fen ? new Chess(fen) : new Chess();
}

/** Rules for a position from the server or a FEN: Fischer when its castling field names rook files. */
export function rulesForFen(fen: string): BoardRules {
    return newRules(isShredderFen(fen), fen);
}

/** New rules of the same variant as a game (a position of it, or its start when none is given). */
export function rulesLike(game: BoardRules, fen?: string): BoardRules {
    return newRules(isChess960(game), fen);
}

/** An independent copy of a game with its move history: Fischer games copy themselves; chess.js through its PGN. */
export function copyRules(source: BoardRules): BoardRules {
    if (source instanceof Chess960) return source.clone();
    const copy = new Chess();
    const pgn = source.pgn();
    if (pgn) copy.loadPgn(pgn);
    else copy.load(source.fen());
    return copy;
}

/** The PGN header of a Fischer game, as the server writes it (odds.pgn_header, game_engine.CHESS960_HEADER). */
const CHESS960_PGN_HEADER = '[Variant "Chess960"]';

/**
 * A game from a server PGN (with its moves), else from its FEN; null when neither loads. It is a Fischer game when the
 * caller says so, when the PGN carries the Variant header, or when the FEN is a Shredder-FEN.
 */
export function rulesFromServer(data: {pgn?: string | null; fen?: string | null}, chess960 = false): BoardRules | null {
    const fischer = chess960 || (data.pgn ?? '').includes(CHESS960_PGN_HEADER);
    const attempt = (load: () => BoardRules): BoardRules | null => {
        try {
            return load();
        } catch {
            return null;
        }
    };
    const fromPgn = data.pgn ? attempt(() => {
        const game = newRules(fischer);
        game.loadPgn(data.pgn as string);
        return game;
    }) : null;
    return fromPgn ?? (data.fen ? attempt(() => newRules(fischer || isShredderFen(data.fen as string), data.fen as string)) : null);
}
