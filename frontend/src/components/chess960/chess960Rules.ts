// --- FILE: frontend/src/components/chess960/chess960Rules.ts ---
// The rules of Fischer Random chess on the client (task 48.35), so a 960 game can be played on the main board like any
// other game - with its legal-move dots, premoves, sounds and move list - instead of a separate page. chess.js (1.4)
// knows every rule but 960 castling (it castles only a king and rooks on their standard squares), and the 960-capable
// chessops is GPL, so this class keeps chess.js for everything else and adds castling itself:
// - a position is a chess.js board without castling rights (chess.js would refuse a Shredder castling field) plus the
//   files of the rooks that may still castle, per side;
// - castling is legal when every square between the king, the rook and their targets (g/f for the h-side rook, c/d
//   for the a-side one) is empty but for the king and that rook, the king is not in check, no square it crosses is
//   attacked, and its target is not attacked once the rook stands on its own target - the rule of python-chess, which
//   judges 960 moves on the server (src/services/game_engine.py, legal_move);
// - a castling move is written as the server writes it: the king takes its own rook (from = king, to = rook), SAN
//   O-O / O-O-O; a click of the king on its target square castles too, unless an ordinary king move goes there;
// - fen() is Shredder-FEN (castling field = the rooks' files, white upper case, files from h to a), as the server
//   stores a 960 game.
// The class answers the part of chess.js's interface the board uses (moves, move, fen, turn, get, board, history,
// undo, load, loadPgn, pgn, the game-over checks), and keeps its own history: after a castling move the chess.js board
// is reloaded from the position, which drops chess.js's own. The server stays the judge of every move; this class only
// lets the board show and premove what the server will accept. Proved against python-chess move by move on reference
// games (__tests__/chess960Vectors.json, made by scripts/dev/make_chess960_vectors.py).

import {Chess} from 'chess.js';
import type {Color, PieceSymbol, Square} from 'chess.js';

/** The files a king and its rook stand on after castling with the h-side rook (king, rook) and the a-side one. */
const CASTLE_TARGETS = {h: {king: 'g', rook: 'f', san: 'O-O', flag: 'k'}, a: {king: 'c', rook: 'd', san: 'O-O-O', flag: 'q'}} as const;
const FILES = 'abcdefgh';
/** The start of a standard game in Shredder-FEN: setup 518 of Fischer chess. */
export const STANDARD_960_FEN = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w HAha - 0 1';
/** The PGN header that marks a Fischer game, as the server writes it (game_engine.CHESS960_HEADER). */
const VARIANT_HEADER = 'Chess960';

/** A move in the shape of chess.js's verbose move, with where a castling king and rook go. */
export interface Move960 {
    color: Color;
    from: Square;
    to: Square;
    piece: PieceSymbol;
    captured?: PieceSymbol;
    promotion?: PieceSymbol;
    /** chess.js flags: n normal, c capture, e en passant, b two-square pawn step, p promotion, k / q castling. */
    flags: string;
    san: string;
    /** The move in the server's UCI notation: castling is king-takes-rook. */
    lan: string;
    before: string;
    after: string;
    /** Castling only: the squares the king and the rook end on. */
    castle?: {kingTo: Square; rookFrom: Square; rookTo: Square};
}

type MoveInput = string | {from: string; to: string; promotion?: string};

const square = (file: string, rank: string) => `${file}${rank}` as Square;
const other = (color: Color): Color => (color === 'w' ? 'b' : 'w');
const backRank = (color: Color) => (color === 'w' ? '1' : '8');
const bareSan = (san: string) => san.replace(/[+#!?]+$/, '').replace(/0/g, 'O');

/** The castling field of a Shredder-FEN: white files upper case, then black, each from h to a; "-" for none. */
function shredderField(rights: Record<Color, string[]>): string {
    const side = (files: string[]) => [...files].sort().reverse().join('');
    const field = side(rights.w).toUpperCase() + side(rights.b);
    return field || '-';
}

export class Chess960 {
    private pos!: Chess;
    private rights: Record<Color, string[]> = {w: [], b: []};
    private start = STANDARD_960_FEN;
    private past: Move960[] = [];

    constructor(fen: string = STANDARD_960_FEN) {
        this.load(fen);
    }

    /**
     * Loads a position (Shredder-FEN, or X-FEN with KQkq meaning the outermost rook); the history starts here. chess.js
     * checks the rest of the FEN and throws on an invalid one.
     */
    load(fen: string): void {
        const parts = fen.trim().split(/\s+/);
        const castling = parts[2] ?? '-';
        if (parts.length > 2) parts[2] = '-';
        this.pos = new Chess(parts.join(' '));
        this.rights = {w: [], b: []};
        for (const letter of castling === '-' ? '' : castling) {
            const color: Color = letter === letter.toUpperCase() ? 'w' : 'b';
            const file = this.rightFile(color, letter.toLowerCase());
            if (file && !this.rights[color].includes(file)) this.rights[color].push(file);
        }
        this.clean();
        this.start = this.fen();
        this.past = [];
    }

    /** The rook file a castling letter names: a file itself, or k / q - the outermost rook on that side of the king. */
    private rightFile(color: Color, letter: string): string | null {
        if (FILES.includes(letter)) return letter;
        const king = this.kingFile(color);
        if (king === null || (letter !== 'k' && letter !== 'q')) return null;
        const rank = backRank(color);
        const files = [...FILES].filter((file) => {
            const piece = this.pos.get(square(file, rank));
            return piece?.type === 'r' && piece.color === color && (letter === 'k' ? file > king : file < king);
        });
        return (letter === 'k' ? files.at(-1) : files[0]) ?? null;
    }

    /** The file of this side's king on its back rank; null when it has left it. */
    private kingFile(color: Color): string | null {
        const rank = backRank(color);
        return [...FILES].find((file) => {
            const piece = this.pos.get(square(file, rank));
            return piece?.type === 'k' && piece.color === color;
        }) ?? null;
    }

    /** Drops castling rights whose king or rook is no longer on its square (as python-chess cleans them). */
    private clean(): void {
        for (const color of ['w', 'b'] as const) {
            const king = this.kingFile(color);
            this.rights[color] = king === null ? [] : this.rights[color].filter((file) => {
                const piece = this.pos.get(square(file, backRank(color)));
                return piece?.type === 'r' && piece.color === color && file !== king;
            });
        }
    }

    /** An independent copy with the same history (the board plays every move on a copy). */
    clone(): Chess960 {
        const copy = new Chess960(this.start);
        copy.pos = new Chess(this.pos.fen(), {skipValidation: true});
        copy.rights = {w: [...this.rights.w], b: [...this.rights.b]};
        copy.past = [...this.past];
        return copy;
    }

    /** The PGN headers a Fischer game carries (customStartFen reads FEN). */
    header(): Record<string, string | null> {
        return {Variant: VARIANT_HEADER, SetUp: '1', FEN: this.start};
    }

    fen(): string {
        const parts = this.pos.fen().split(' ');
        parts[2] = shredderField(this.rights);
        return parts.join(' ');
    }

    turn(): Color {
        return this.pos.turn();
    }

    get(at: Square) {
        return this.pos.get(at);
    }

    board() {
        return this.pos.board();
    }

    put(piece: {type: PieceSymbol; color: Color}, at: Square): boolean {
        const done = this.pos.put(piece, at);
        this.clean();
        return done;
    }

    remove(at: Square) {
        const piece = this.pos.remove(at);
        this.clean();
        return piece;
    }

    /** Back to the position the game started from. */
    reset(): void {
        this.load(this.start);
    }

    isCheck(): boolean {
        return this.pos.inCheck();
    }

    inCheck(): boolean {
        return this.pos.inCheck();
    }

    /** The castling moves of the side to move (see the file comment for the rule). */
    private castles(): Move960[] {
        const color = this.turn();
        const king = this.kingFile(color);
        if (king === null || this.pos.inCheck()) return [];
        const rank = backRank(color);
        const kingSq = square(king, rank);
        const before = this.fen();
        const found: Move960[] = [];
        for (const rookFile of this.rights[color]) {
            const target = CASTLE_TARGETS[rookFile > king ? 'h' : 'a'];
            const rookSq = square(rookFile, rank);
            const kingTo = square(target.king, rank);
            const rookTo = square(target.rook, rank);
            const span = [king, rookFile, target.king, target.rook].map((file) => FILES.indexOf(file));
            const blocked = [...FILES].slice(Math.min(...span), Math.max(...span) + 1)
                .some((file) => file !== king && file !== rookFile && this.pos.get(square(file, rank)));
            if (blocked) continue;
            // The king's path with the king lifted off the board, then its target with the rook already on its own.
            const probe = new Chess(this.pos.fen(), {skipValidation: true});
            probe.remove(kingSq);
            const step = Math.sign(FILES.indexOf(target.king) - FILES.indexOf(king));
            let crossed = false;
            for (let at = FILES.indexOf(king); at !== FILES.indexOf(target.king); at += step) {
                if (probe.isAttacked(square(FILES[at], rank), other(color))) crossed = true;
            }
            probe.remove(rookSq);
            probe.put({type: 'r', color}, rookTo);
            if (crossed || probe.isAttacked(kingTo, other(color))) continue;
            const after = this.castledFen(kingSq, rookSq, kingTo, rookTo);
            const next = new Chess(after.replace(/ \S+ (\S+ \d+ \d+)$/, ' - $1'), {skipValidation: true});
            const suffix = next.isCheckmate() ? '#' : next.inCheck() ? '+' : '';
            found.push({color, from: kingSq, to: rookSq, piece: 'k', flags: target.flag, san: target.san + suffix,
                lan: `${kingSq}${rookSq}`, before, after, castle: {kingTo, rookFrom: rookSq, rookTo}});
        }
        return found;
    }

    /** The Shredder-FEN after castling: king and rook moved, this side's rights gone, the move counters advanced. */
    private castledFen(kingSq: Square, rookSq: Square, kingTo: Square, rookTo: Square): string {
        const color = this.turn();
        const board = new Chess(this.pos.fen(), {skipValidation: true});
        board.remove(kingSq);
        board.remove(rookSq);
        board.put({type: 'k', color}, kingTo);
        board.put({type: 'r', color}, rookTo);
        const [, , , , halfmove, fullmove] = this.pos.fen().split(' ');
        const rights = {...this.rights, [color]: []};
        return [board.fen().split(' ')[0], other(color), shredderField(rights), '-', Number(halfmove) + 1,
            Number(fullmove) + (color === 'b' ? 1 : 0)].join(' ');
    }

    /** Every legal move of the side to move: chess.js's ordinary moves and the castling moves of this class. */
    private legal(): Move960[] {
        const before = this.fen();
        const ordinary = this.pos.moves({verbose: true}).map((move) => ({
            color: move.color, from: move.from, to: move.to, piece: move.piece, captured: move.captured,
            promotion: move.promotion, flags: move.flags, san: move.san, lan: move.lan, before,
            after: this.afterOrdinary(move.from, move.to, move.piece, move.captured, move.after),
        } as Move960));
        return [...ordinary, ...this.castles()];
    }

    /** The Shredder-FEN after an ordinary move: chess.js's position with the castling rights the move leaves. */
    private afterOrdinary(from: Square, to: Square, piece: PieceSymbol, captured: PieceSymbol | undefined,
                          chessJsAfter: string): string {
        const color = this.turn();
        const rights = {w: [...this.rights.w], b: [...this.rights.b]};
        if (piece === 'k') rights[color] = [];
        if (piece === 'r' && from[1] === backRank(color)) rights[color] = rights[color].filter((file) => file !== from[0]);
        if (captured === 'r' && to[1] === backRank(other(color))) {
            rights[other(color)] = rights[other(color)].filter((file) => file !== to[0]);
        }
        const parts = chessJsAfter.split(' ');
        parts[2] = shredderField(rights);
        return parts.join(' ');
    }

    moves(): string[];
    moves(options: {square?: Square; verbose?: false}): string[];
    moves(options: {square?: Square; verbose: true}): Move960[];
    moves(options: {square?: Square; verbose?: boolean} = {}): string[] | Move960[] {
        const all = this.legal().filter((move) => !options.square || move.from === options.square);
        return options.verbose ? all : all.map((move) => move.san);
    }

    /**
     * The legal move a SAN, a UCI string or {from, to, promotion} names; null when none. An ordinary move is asked of
     * chess.js alone (one move, not the whole list with a position after each: a live game replays its whole PGN on
     * every snapshot, review of task 48.35); the castling moves are built only for an input that may name one.
     */
    private find(input: MoveInput): Move960 | null {
        if (typeof input === 'string') {
            const wanted = bareSan(input);
            if (wanted === 'O-O' || wanted === 'O-O-O') return this.castles().find((move) => bareSan(move.san) === wanted) ?? null;
            if (/^[a-h][1-8][a-h][1-8][qrbn]?$/i.test(input)) {
                return this.find({from: input.slice(0, 2), to: input.slice(2, 4), promotion: input.slice(4) || undefined});
            }
            return this.ordinary(input);
        }
        const promotion = input.promotion?.toLowerCase();
        const piece = this.pos.get(input.from as Square);
        const lastRank = input.to[1] === '1' || input.to[1] === '8';
        const ordinary = piece ? this.ordinary({from: input.from, to: input.to,
            promotion: piece.type === 'p' && lastRank ? promotion ?? 'q' : undefined}) : null;
        if (ordinary || piece?.type !== 'k') return ordinary;
        // The king onto its own rook or onto its castling square castles (an ordinary king move there wins, above).
        return this.castles().find((move) => move.from === input.from
            && (move.to === input.to || move.castle?.kingTo === input.to)) ?? null;
    }

    /** An ordinary move as chess.js plays it, with the Shredder-FEN after it; null when chess.js refuses it. */
    private ordinary(input: string | {from: string; to: string; promotion?: string}): Move960 | null {
        const probe = new Chess(this.pos.fen(), {skipValidation: true});
        let played;
        try {
            played = probe.move(input);
        } catch {
            return null;
        }
        return {color: played.color, from: played.from, to: played.to, piece: played.piece, captured: played.captured,
            promotion: played.promotion, flags: played.flags, san: played.san, lan: played.lan, before: this.fen(),
            after: this.afterOrdinary(played.from, played.to, played.piece, played.captured, played.after)};
    }

    /** Plays a move (SAN, UCI or {from, to, promotion}); throws on an illegal one, as chess.js does. */
    move(input: MoveInput): Move960 {
        const move = this.find(input);
        if (!move) throw new Error(`Invalid move: ${typeof input === 'string' ? input : JSON.stringify(input)}`);
        const rights = this.rightsOf(move.after);
        if (move.castle) {
            this.pos = new Chess(move.after.replace(/^(\S+ \S+) \S+/, '$1 -'), {skipValidation: true});
        } else {
            this.pos.move({from: move.from, to: move.to, promotion: move.promotion});
        }
        this.rights = rights;
        this.past.push(move);
        return move;
    }

    /** The castling rights a Shredder-FEN gives. */
    private rightsOf(fen: string): Record<Color, string[]> {
        const field = fen.split(' ')[2] ?? '-';
        const rights: Record<Color, string[]> = {w: [], b: []};
        for (const letter of field === '-' ? '' : field) {
            rights[letter === letter.toUpperCase() ? 'w' : 'b'].push(letter.toLowerCase());
        }
        return rights;
    }

    undo(): Move960 | null {
        const move = this.past.pop();
        if (!move) return null;
        const past = this.past;
        const start = this.start;
        this.load(move.before);
        this.past = past;
        this.start = start;
        return move;
    }

    history(): string[];
    history(options: {verbose: false}): string[];
    history(options: {verbose: true}): Move960[];
    history(options: {verbose?: boolean} = {}): string[] | Move960[] {
        return options.verbose ? [...this.past] : this.past.map((move) => move.san);
    }

    // Castling is never legal out of check, so the mate needs chess.js's moves alone; the stalemate counts castling too.
    isCheckmate(): boolean {
        return this.pos.inCheck() && this.pos.moves().length === 0;
    }

    isStalemate(): boolean {
        return !this.pos.inCheck() && this.pos.moves().length === 0 && this.castles().length === 0;
    }

    isInsufficientMaterial(): boolean {
        return this.pos.isInsufficientMaterial();
    }

    isDrawByFiftyMoves(): boolean {
        return Number(this.pos.fen().split(' ')[4]) >= 100;
    }

    /** The same position (pieces, side to move, castling, en passant) for the third time in this game. */
    isThreefoldRepetition(): boolean {
        const key = (fen: string) => fen.split(' ').slice(0, 4).join(' ');
        const now = key(this.fen());
        return [...this.past.map((move) => key(move.before)), now].filter((fen) => fen === now).length >= 3;
    }

    isDraw(): boolean {
        return this.isStalemate() || this.isInsufficientMaterial() || this.isDrawByFiftyMoves() || this.isThreefoldRepetition();
    }

    isGameOver(): boolean {
        return this.isCheckmate() || this.isDraw();
    }

    /** The game as PGN with the headers a Fischer game needs (Variant, SetUp, FEN), as the server writes it. */
    pgn(): string {
        const [, , , , , fullmove] = this.start.split(' ');
        let number = Number(fullmove) || 1;
        let white = this.start.split(' ')[1] !== 'b';
        const tokens: string[] = [];
        this.past.forEach((move, index) => {
            if (white) tokens.push(`${number}.`);
            else if (index === 0) tokens.push(`${number}...`);
            tokens.push(move.san);
            if (!white) number += 1;
            white = !white;
        });
        return [`[Variant "${VARIANT_HEADER}"]`, '[SetUp "1"]', `[FEN "${this.start}"]`, '', tokens.join(' ')].join('\n');
    }

    /** Loads a PGN of a Fischer game (its FEN header is the start); throws on a move that is not legal. */
    loadPgn(pgn: string): void {
        const fen = /\[FEN "([^"]+)"\]/.exec(pgn)?.[1] ?? STANDARD_960_FEN;
        this.load(fen);
        // Header lines are dropped whole: a header value may hold a bracket or a brace of its own (a player's name).
        const movetext = pgn.split(/\r?\n/).filter((line) => !line.trimStart().startsWith('[')).join(' ')
            .replace(/\{[^}]*\}/g, ' ').replace(/\([^)]*\)/g, ' ');
        for (const token of movetext.split(/\s+/)) {
            const san = token.replace(/^\d+\.+/, '');
            if (!san || /^(1-0|0-1|1\/2-1\/2|\*)$/.test(san) || /^\$\d+$/.test(san)) continue;
            this.move(san);
        }
    }
}
