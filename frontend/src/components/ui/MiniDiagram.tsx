// --- FILE: frontend/src/components/ui/MiniDiagram.tsx ---
// Mini diagram (shared design components; docs/ARCHITECTURE.md#regence-shared-design-components): a position drawn without
// interaction, on the player's own board theme and piece set (config/boardAppearance.ts, kept in localStorage). An invalid
// FEN draws nothing at all, never an empty board. orientation "black" turns the board, so a preview shows the position from
// the side the player will play (an exercise for Black). The grid has eight equal rows as well as eight columns
// (grid-rows-8): an implicit row takes its height from its content, so an empty rank shrank under the ranks with pieces -
// on every diagram since the first one (task 30.1), until task 48.31 put many side by side. Every square spans the same
// whole number of device pixels of the screen it is on, and so does the frame (ui/boardGeometry.ts with the ratio of
// hooks/useDevicePixelRatio.ts): at a fractional size the browser painted neighbouring squares up to two pixels apart
// (owner, 24.12.2026, at 125 %). A trainer's board may have no kings (the vision drills' pieces, a lone knight, the empty
// board of the coordinates): with kingless such a position is drawn when its placement is well formed (eight ranks of
// eight squares), still never a broken one; and the squares the exercise marks are drawn as its own board draws them,
// with the same marks (ui/squareMarks.ts) under the pieces - highlighted (puzzles/PuzzleBoard.tsx: the piece to move, a
// quiz's square), dotted (trainers/CoordinateGames.tsx: the square a coordinate drill asks about) or starred (a path's
// target, a corner sign beside a piece).
// DiagramSlot holds a diagram's exact place while there is no position: a trainer's emblem (task 48.31, step 7) or a
// position still loading, so the card does not move when it arrives; drawsPosition tells beforehand whether a FEN draws, so
// a card can keep its emblem for a position from the server that does not (task 48.31, step 8). Used by attachment cards
// (social/AttachmentCard.tsx), simul boards (simuls/SimulPage.tsx), the Watch page (watch/WatchPage.tsx) and position
// cards (ui/PositionCard.tsx).

import {useMemo} from 'react';
import type {ReactNode} from 'react';
import {Chess} from 'chess.js';
import {boardThemeOf, getPieceSvgUrl, getSavedBoardThemeKey, getSavedPieceSetKey} from '../../config/boardAppearance';
import {useDevicePixelRatio} from '../../hooks/useDevicePixelRatio';
import {SQUARE_DOT_CLASS, SQUARE_TINT_CLASS} from './squareMarks';
import {diagramGeometry} from './boardGeometry';

/** The side at the bottom of the diagram. */
export type DiagramOrientation = 'white' | 'black';

/** What an exercise's own board adds to a position: no kings, highlighted, dotted and starred squares. */
export interface DiagramMarks {
    /** Draw a position without kings (a trainer's board) when its placement is well formed. */
    kingless?: boolean;
    /** Squares highlighted as the exercise's board highlights them: the piece to move, a quiz's square. */
    highlights?: readonly string[];
    /** Squares dotted as a coordinate drill's board dots the square it asks about. */
    dots?: readonly string[];
    /** Squares starred as the exercise's board stars them: the target of a path. */
    stars?: readonly string[];
}

interface MiniDiagramProps extends DiagramMarks {
    fen: string;
    /** The side of the squares in CSS px, rounded down to whole device pixels; the frame is drawn around them. */
    size?: number;
    orientation?: DiagramOrientation;
}

/** File letters from a to h: the drawn column's file from White's side. */
const FILES = 'abcdefgh';
/** A star's size as a share of its square: on an empty square it is the square's mark, beside a piece a corner sign. */
const STAR_EMPTY_SHARE = 0.75;
const STAR_PIECE_SHARE = 0.45;

/** A FEN placement that draws a board: eight ranks of piece letters and digits, every rank eight squares long. */
function wellFormedPlacement(placement: string): boolean {
    const ranks = placement.split('/');
    return ranks.length === 8 && ranks.every((rank) => /^[pnbrqkPNBRQK1-8]+$/.test(rank)
        && [...rank].reduce((squares, c) => squares + (c >= '1' && c <= '8' ? Number(c) : 1), 0) === 8);
}

/** The rows of the position from the top of the diagram; null for a FEN that is not drawn. */
function boardRows(fen: string, kingless: boolean) {
    // A position without kings fails chess.js's own check, so a trainer's board is checked by its placement instead.
    return kingless && wellFormedPlacement(fen.split(' ')[0])
        ? new Chess(fen, {skipValidation: true}).board()
        : new Chess(fen).board();
}

/** Whether a FEN draws a diagram (MiniDiagram draws nothing for one that does not): a card keeps its place otherwise. */
export function drawsPosition(fen: string, kingless = false): boolean {
    try {
        boardRows(fen, kingless);
        return true;
    } catch {
        return false;
    }
}

/** Position diagram without interaction; an invalid FEN gives no empty board at all. */
export function MiniDiagram({fen, size = 160, orientation = 'white', kingless = false, highlights = [], dots = [], stars = []}: MiniDiagramProps) {
    const ratio = useDevicePixelRatio();
    const board = useMemo(() => {
        try {
            // board() is a fresh array of rows from the 8th rank down: turned in place for Black's side.
            const rows = boardRows(fen, kingless);
            return orientation === 'black' ? rows.reverse().map((row) => row.reverse()) : rows;
        } catch {
            return null;
        }
    }, [fen, orientation, kingless]);
    if (!board) return null;
    const theme = boardThemeOf(getSavedBoardThemeKey());
    const pieces = getSavedPieceSetKey();
    const {side, frame} = diagramGeometry(size, ratio);
    const squareOf = (r: number, f: number) => (orientation === 'black' ? `${FILES[7 - f]}${r + 1}` : `${FILES[f]}${8 - r}`);
    return (
        <div className="grid grid-cols-8 grid-rows-8 box-content rounded-sm overflow-hidden border-black/60"
             style={{width: side, height: side, borderWidth: frame}}
             data-testid="mini-diagram" data-orientation={orientation}>
            {/* The corner squares are light from either side (a8 and h1), so the colour follows the drawn row and column. */}
            {board.flatMap((row, r) => row.map((piece, f) => {
                const square = squareOf(r, f);
                return (
                    <div key={`${r}${f}`} className="relative flex items-center justify-center"
                         style={{backgroundColor: (r + f) % 2 === 1 ? theme.dark : theme.light}}>
                        {highlights.includes(square) && <div data-testid={`mini-diagram-highlight-${square}`} className={SQUARE_TINT_CLASS}/>}
                        {dots.includes(square) && <span data-testid={`mini-diagram-dot-${square}`} className={SQUARE_DOT_CLASS}/>}
                        {/* Positioned, so the piece stands over the marks of its square, as on the exercise's board. */}
                        {piece && <img loading="lazy" decoding="async" src={getPieceSvgUrl(pieces, piece.color, piece.type)} alt="" draggable={false} className="relative w-[88%] h-[88%]"/>}
                        {stars.includes(square) && (
                            <span data-testid={`mini-diagram-star-${square}`} aria-hidden="true"
                                  className={`absolute leading-none text-yellow-400 drop-shadow-[0_1px_1px_rgba(0,0,0,0.8)] ${piece ? 'top-0 right-0' : ''}`}
                                  style={{fontSize: Math.round((side / 8) * (piece ? STAR_PIECE_SHARE : STAR_EMPTY_SHARE))}}>★</span>
                        )}
                    </div>
                );
            }))}
        </div>
    );
}

/**
 * A diagram's exact place without a position: a trainer's emblem (children) or nothing while the position loads. The
 * same geometry as MiniDiagram, so a diagram that arrives takes the place without moving the card.
 */
export function DiagramSlot({size = 160, children}: { size?: number; children?: ReactNode }) {
    const ratio = useDevicePixelRatio();
    const {side, frame} = diagramGeometry(size, ratio);
    return (
        <div className="flex items-center justify-center box-content rounded-sm border-amber-900/40 bg-black/25 text-amber-300"
             style={{width: side, height: side, borderWidth: frame}} data-testid="diagram-slot">
            {children}
        </div>
    );
}
