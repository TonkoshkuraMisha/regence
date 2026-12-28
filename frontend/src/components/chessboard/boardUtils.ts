// --- FILE: frontend/src/components/chessboard/boardUtils.ts ---
// Constants and pure functions of the board (extracted from Chessboard.tsx): board size by window, material
// advantage, a copy of the chess.js game, a game's starting position, FEN validation, laying moves out in pairs, a pawn move
// that promotes, the result of a finished position (48.13 step 32), the board's axes by orientation and the squares a piece
// can go to (step 34: one rule for the play board, the auxiliary board and the puzzle board), a square's shade (step 45), the position after a take-back (step 48), the side to move and the other colour (step 51). No server needed:
// the chess rules are the chess.js library, the texts are the message catalog (board.* keys).

import {copyRules, rulesForFen} from './rules';
import type {BoardRules, RulesMove} from './rules';
import {t} from '../../i18n';

/** Files left to right and ranks top to bottom, as White sees them. */
export const FILES = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h'];
export const RANKS = ['8', '7', '6', '5', '4', '3', '2', '1'];

/** The ranks top to bottom and the files left to right as drawn: White's view, or Black's (flipped). */
export function boardAxes(flipped: boolean): { ranks: string[]; files: string[] } {
    return flipped ? {ranks: [...RANKS].reverse(), files: [...FILES].reverse()} : {ranks: RANKS, files: FILES};
}

/** The colour a player asks for before a game: one side, or the server's / the board's random draw (task 48.13, step 80). */
export type ColorPref = 'white' | 'black' | 'random';

/** A colour as chess.js names it in a FEN and on a piece: 'w' or 'b' (task 48.13, step 69). */
export function colorLetter(color: 'white' | 'black'): 'w' | 'b' {
    return color === 'white' ? 'w' : 'b';
}

/** The colour name of chess.js's letter ('w' is white, anything else black - the FEN's side-to-move field) (step 69). */
export function letterColor(letter: string): 'white' | 'black' {
    return letter === 'w' ? 'white' : 'black';
}

/** The side to move in a position, as a colour name (task 48.13, step 51: one rule instead of a dozen inline copies). */
export function turnColor(position: Pick<BoardRules, 'turn'>): 'white' | 'black' {
    return letterColor(position.turn());
}

/** The other side's colour: the opponent's, the flipped orientation (step 51). */
export function otherColor(color: 'white' | 'black'): 'white' | 'black' {
    return color === 'white' ? 'black' : 'white';
}

/**
 * The position after a take-back (task 48.13, step 48): on the free board one half-move goes; in a bot game the bot's
 * reply goes too, so the turn comes back to the player (no second undo when the player's own move was the only one). A
 * copy - the given game is not changed.
 */
export function takeBackPosition(source: BoardRules, botGame: boolean, myColor: 'white' | 'black'): BoardRules {
    const next = cloneChessInstance(source);
    next.undo();
    if (botGame && next.history().length > 0 && turnColor(next) !== myColor) next.undo();
    return next;
}

/** A dark square: a1 is dark, and the shade alternates along files and ranks. */
export function isDarkSquare(square: string): boolean {
    return (FILES.indexOf(square[0]) + Number(square[1])) % 2 === 1;
}

/**
 * The squares the piece on `square` can legally go to (the hint dots); none for an empty or invalid square. A Fischer
 * castling move shows on both its squares: the king's own rook (how the server writes it) and the king's target.
 */
export function moveTargets(position: BoardRules, square: string): Set<string> {
    try {
        return new Set(position.moves({square: square as never, verbose: true})
            .flatMap((m) => (m.castle ? [m.to, m.castle.kingTo] : [m.to]) as string[]));
    } catch {
        return new Set();
    }
}

/** Board side limits in pixels (the size slider and the resize corner). */
export const MIN_BOARD_SIZE = 280;
export const MAX_BOARD_SIZE = 860;

/**
 * Window width (px) from which the game page has three columns side by side (Tailwind xl): the player bars then stand in the
 * right column beside the board, not above and below it (owner decision 29.11, as on lichess), and the board gains their height.
 */
export const WIDE_LAYOUT_MIN_WIDTH = 1280;

/** The media query of the wide layout, for useMediaQuery (Chessboard.tsx). */
export const WIDE_LAYOUT_QUERY = `(min-width: ${WIDE_LAYOUT_MIN_WIDTH}px)`;

/**
 * Height of the markup around the board on a narrow game page, in px: the site header (53), the page padding (2 x 6), the two
 * player bars (2 x 36) and the gaps between them and the board (2 x 4), plus a few px of slack. The board takes the rest of the
 * window height: the larger it is, the larger the pieces (a smaller board than on other chess sites was a complaint, 29.11).
 */
export const BOARD_VERTICAL_CHROME_PX = 148;

/** The game page's side margins a narrow window leaves around the board, px (the board is never wider than the rest). */
export const BOARD_WINDOW_MARGIN_PX = 24;

/**
 * The same on the wide layout, where the player bars are beside the board: the site header (53), the page padding
 * (2 x 6) and a few px of slack.
 */
export const BOARD_WIDE_VERTICAL_CHROME_PX = 68;

/**
 * Width of the two side columns with their gaps on the wide layout (xl:w-[320px] + xl:w-[310px] + gaps). They were 400 and
 * 390 px until task 48.41: on a 1280 x 720 laptop window they left the board 424 px of the 652 the height allowed.
 */
export const BOARD_SIDE_COLUMNS_PX = 690;

/**
 * Window width from which the side columns of the game page are wider (Tailwind 2xl: 2xl:w-[440px] and 2xl:w-[430px] in
 * Chessboard.tsx), and their width with the same gaps. Without it the board took those 80 px at 1536-1919 px and pushed
 * the right column past the screen edge (the layout e2e caught it at 1600 px).
 */
export const WIDER_COLUMNS_MIN_WIDTH = 1536;
export const BOARD_SIDE_COLUMNS_2XL_PX = 930;

/**
 * The window widths of the narrow side columns of the wide layout (xl:w-[320px] and xl:w-[310px], task 48.41): from
 * WIDE_LAYOUT_MIN_WIDTH up to WIDER_COLUMNS_MIN_WIDTH, where they widen to 440 and 430 px. What stands in them gets
 * compact there: the player bars (PlayerInfoBar) and the side panel's tabs (Chessboard.tsx).
 */
export const NARROW_SIDE_COLUMN_QUERY = `(min-width: ${WIDE_LAYOUT_MIN_WIDTH}px) and (max-width: ${WIDER_COLUMNS_MIN_WIDTH - 1}px)`;

/**
 * The board frame around the squares, px; dropping a dragged piece counts from it. 0 since 29.11: the wooden frame was
 * removed, the squares go to the rounded edge (more room for the pieces and a softer look).
 */
export const BOARD_FRAME_PX = 0;

export type PromotionPiece = 'q' | 'n' | 'r' | 'b';

// The piece name is read from the catalog at display time (a getter): a language change updates the label without a reload.
function promotionOption(type: PromotionPiece): { type: PromotionPiece; readonly label: string } {
    return {
        type,
        get label() {
            return t(`board.pieces.${type}`);
        },
    };
}

/** A pawn going to the last rank (8th for White, 1st for Black) promotes: the board asks which piece it becomes. */
export function isPromotionMove(piece: { type: string; color: string }, to: string): boolean {
    return piece.type === 'p' && to[1] === (piece.color === 'w' ? '8' : '1');
}

/** The result where `color` wins, as a PGN result (task 48.13, step 72). */
export function winFor(color: 'white' | 'black'): '1-0' | '0-1' {
    return color === 'white' ? '1-0' : '0-1';
}

/** The result of a position where the game is over: mate - the side that gave it won, otherwise a draw. */
export function finishedPositionResult(position: BoardRules): '1-0' | '0-1' | '1/2-1/2' {
    if (!position.isCheckmate()) return '1/2-1/2';
    return winFor(otherColor(turnColor(position)));
}

/** Pieces to choose on pawn promotion, in display order (PromotionDialog). */
export const PROMOTION_OPTIONS: Array<{ type: PromotionPiece; readonly label: string }> = [
    promotionOption('q'),
    promotionOption('n'),
    promotionOption('r'),
    promotionOption('b'),
];

/**
 * The largest board side that fits the window. On the wide layout (from WIDE_LAYOUT_MIN_WIDTH): the window height minus
 * BOARD_WIDE_VERTICAL_CHROME_PX and the width minus BOARD_SIDE_COLUMNS_PX (BOARD_SIDE_COLUMNS_2XL_PX from
 * WIDER_COLUMNS_MIN_WIDTH); narrower: the height minus
 * BOARD_VERTICAL_CHROME_PX (the player bars are above and below the board) and the full width minus 24 px. Not less than
 * MIN_BOARD_SIZE and not more than MAX_BOARD_SIZE.
 */
export function getMaxViewportBoardSize(): number {
    if (typeof window === 'undefined') return 560;
    const wide = window.innerWidth >= WIDE_LAYOUT_MIN_WIDTH;
    const availableHeight = window.innerHeight - (wide ? BOARD_WIDE_VERTICAL_CHROME_PX : BOARD_VERTICAL_CHROME_PX);
    const limit = Math.min(availableHeight, boardWidthRoomPx(), MAX_BOARD_SIZE);
    return Math.max(MIN_BOARD_SIZE, Math.min(limit, window.innerWidth - BOARD_WINDOW_MARGIN_PX));
}

/**
 * The width the board's row has in the window: on the wide layout the window less the two side columns with their gaps
 * (BOARD_SIDE_COLUMNS_PX, BOARD_SIDE_COLUMNS_2XL_PX from WIDER_COLUMNS_MIN_WIDTH), narrower the window less its margins.
 * Something beside the board in that row (the game viewer's evaluation bar) takes its room out of it (useMainBoardSide).
 */
export function boardWidthRoomPx(): number {
    if (typeof window === 'undefined') return MAX_BOARD_SIZE;
    if (window.innerWidth < WIDE_LAYOUT_MIN_WIDTH) return window.innerWidth - BOARD_WINDOW_MARGIN_PX;
    return window.innerWidth - (window.innerWidth >= WIDER_COLUMNS_MIN_WIDTH ? BOARD_SIDE_COLUMNS_2XL_PX : BOARD_SIDE_COLUMNS_PX);
}

/**
 * The size a board is drawn at (task 48.13, step 74; the main board's side, useMainBoardSide): the chosen size, no wider than
 * the window less the page's margins (when there is a window), and - once the free height is measured
 * (useBoardHeightFit) - no taller than it, though never below MIN_BOARD_SIZE.
 */
export function drawnBoardPx(
    boardSize: number, windowWidth: number | null, marginPx: number, heightFitPx: number | null,
): number {
    const widthFitPx = windowWidth === null ? boardSize : Math.min(boardSize, windowWidth - marginPx);
    return heightFitPx === null ? widthFitPx : Math.min(widthFitPx, Math.max(heightFitPx, MIN_BOARD_SIZE));
}

/** The window's width for drawnBoardPx: null outside a browser. */
export function windowWidth(): number | null {
    return typeof window !== 'undefined' ? window.innerWidth : null;
}

/**
 * localStorage key of the board side the player set by hand (the resize corner or the size slider). No entry means "the
 * largest that fits": the board follows the window and the markup around it. The key is _v2 since 29.11: the old
 * regence_board_size also kept the "largest" choice as a number, and that number then capped the board after the markup
 * around it got smaller (the owner saw a board smaller than the page allowed). Old values are ignored.
 */
export const BOARD_SIZE_STORAGE_KEY = 'regence_board_size_v2';

/** The board side saved by the player; unavailable storage (private mode) counts as "not saved". */
export function savedBoardSize(): string | null {
    try {
        return localStorage.getItem(BOARD_SIZE_STORAGE_KEY);
    } catch {
        return null;
    }
}

/**
 * Remembers the board side the player set: a side smaller than fits is stored; the largest that fits (or more) clears
 * the entry, so the board stays the largest when the window or the page grows. Unavailable storage (private mode) only
 * means the size is not remembered after a reload.
 */
export function saveBoardSize(size: number, maxFit: number = getMaxViewportBoardSize()): void {
    try {
        if (size >= maxFit) localStorage.removeItem(BOARD_SIZE_STORAGE_KEY);
        else localStorage.setItem(BOARD_SIZE_STORAGE_KEY, String(size));
    } catch {
        // Private mode: the size lives until the page is reloaded.
    }
}

/**
 * Board side for the current window: the one saved by the player (savedBoardSize), but no larger than
 * fits; without a saved one, the largest that fits. Called on opening and on every window change,
 * so the board both shrinks and grows again when the window is enlarged (before, it only shrank).
 */
export function fittedBoardSize(saved: string | null, maxFit: number = getMaxViewportBoardSize()): number {
    const parsed = saved === null ? NaN : Number(saved);
    return !Number.isNaN(parsed) && parsed >= MIN_BOARD_SIZE ? Math.min(parsed, maxFit) : maxFit;
}

/** Default board size: the largest that fits the window (double-click on the resize corner). */
export function getDefaultBoardSize(): number {
    if (typeof window !== 'undefined') {
        return getMaxViewportBoardSize();
    }
    return 540;
}

/** Nominal piece values in pawns: only for the advantage line by the player's name, it does not affect the game. */
export const PIECE_VALUES: Record<string, number> = {p: 1, n: 3, b: 3, r: 5, q: 9, k: 0};

/**
 * Material advantage and "captured" pieces by the board position (boardState is the board() result from chess.js).
 * Captured pieces are computed as the difference from the full starting set, not from the capture history: a promoted pawn
 * looks captured, and in a game from a non-standard position the list is meaningless (Chessboard then does not show it).
 * whiteCapturedSymbols are the black pieces captured by White, and vice versa.
 */
export function calculateMaterialBalance(boardState: ReturnType<BoardRules['board']>) {
    const startCounts: Record<string, number> = {p: 8, n: 2, b: 2, r: 2, q: 1};
    const currentWhite: Record<string, number> = {p: 0, n: 0, b: 0, r: 0, q: 0};
    const currentBlack: Record<string, number> = {p: 0, n: 0, b: 0, r: 0, q: 0};

    let whiteScore = 0;
    let blackScore = 0;

    for (const row of boardState) {
        for (const cell of row) {
            if (!cell) continue;
            const val = PIECE_VALUES[cell.type] || 0;
            if (cell.color === 'w') {
                whiteScore += val;
                if (currentWhite[cell.type] !== undefined) currentWhite[cell.type]++;
            } else {
                blackScore += val;
                if (currentBlack[cell.type] !== undefined) currentBlack[cell.type]++;
            }
        }
    }

    const whiteCapturedSymbols: string[] = [];
    const blackCapturedSymbols: string[] = [];
    const order = ['q', 'r', 'b', 'n', 'p'];
    const glyphs: Record<string, string> = {q: '♛', r: '♜', b: '♝', n: '♞', p: '♟'};

    for (const t of order) {
        const missingBlack = Math.max(0, startCounts[t] - currentBlack[t]);
        for (let i = 0; i < missingBlack; i++) whiteCapturedSymbols.push(glyphs[t]);

        const missingWhite = Math.max(0, startCounts[t] - currentWhite[t]);
        for (let i = 0; i < missingWhite; i++) blackCapturedSymbols.push(glyphs[t]);
    }

    return {
        whiteAdvantage: Math.max(0, whiteScore - blackScore),
        blackAdvantage: Math.max(0, blackScore - whiteScore),
        whiteCapturedSymbols,
        blackCapturedSymbols
    };
}

/** Independent copy of the game with its move history, of the same variant (rules.ts, copyRules). */
export const cloneChessInstance = copyRules;

/**
 * The move played on a copy of the game (48.13 step 94): the new position and the move, or null when the move is not
 * legal there. chess.js throws on an illegal move; a caller that took the move from the server or probes a promotion
 * gets null instead, so it is never interrupted half-way. The given game is not changed.
 */
export function tryMove(source: BoardRules, move: string | {from: string; to: string; promotion?: string}): {next: BoardRules; move: RulesMove} | null {
    const next = cloneChessInstance(source);
    try {
        return {next, move: next.move(move)};
    } catch {
        return null;
    }
}

export const STANDARD_START_FEN = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';

/** Starting position of the game if it is not the ordinary setup (from the FEN header in the PGN), otherwise null. */
export function customStartFen(source: BoardRules): string | null {
    const fen = source.header().FEN;
    return fen && fen !== STANDARD_START_FEN ? fen : null;
}

/**
 * Validates a FEN by the same rules as the board (rules.ts: chess.js, or the Fischer rules for a Shredder-FEN); returns an error text in the player's language or null.
 * A position in which the game is already over (mate, stalemate, draw) is also rejected: there is nothing to play from it.
 */
export function validateFen(fen: string): string | null {
    try {
        const probe = rulesForFen(fen.trim());
        if (probe.isGameOver()) return t('board.fenGameOver');
        return null;
    } catch {
        return t('board.fenInvalid');
    }
}

/** Move list row: move number, White's move and Black's move with their indices in the ply history. */
export interface HalfMovePair {
    moveNumber: number;
    /** undefined and whiteIdx === -1 mean the game started with Black's move, the first pair has no White move. */
    whiteSan?: string;
    whiteIdx: number;
    blackSan?: string;
    blackIdx?: number;
}

/**
 * Lays plies out in "white / black" pairs. A game from a custom position may
 * start with Black's move and not at move one: the number and side are taken from its FEN.
 */
export function pairHalfMoves(history: Array<{ san: string }>, startFen?: string | null): HalfMovePair[] {
    const fenParts = (startFen ?? '').trim().split(/\s+/);
    const blackStarts = fenParts[1] === 'b';
    const firstMoveNumber = Number(fenParts[5]) > 0 ? Number(fenParts[5]) : 1;

    const pairs: HalfMovePair[] = [];
    history.forEach((move, idx) => {
        const ply = idx + (blackStarts ? 1 : 0);
        const moveNumber = firstMoveNumber + Math.floor(ply / 2);
        if (ply % 2 === 0) {
            pairs.push({moveNumber, whiteSan: move.san, whiteIdx: idx});
        } else if (pairs.length === 0) {
            pairs.push({moveNumber, whiteIdx: -1, blackSan: move.san, blackIdx: idx});
        } else {
            pairs[pairs.length - 1].blackSan = move.san;
            pairs[pairs.length - 1].blackIdx = idx;
        }
    });
    return pairs;
}

