// --- FILE: frontend/src/components/puzzles/PuzzleBoard.tsx ---
// Puzzle board (task 13.3): a move by dragging a piece (mouse, finger, pen) or by two clicks, a piece and then a square;
// piece choice on promotion (puzzles sometimes have an underpromotion), last-move highlight and hints.
// Pieces and colours come from the player's settings. With onSquare a click selects a square, not a move (defence exercises, task 13.6);
// a page that assembles moves from those clicks asks the board for the promotion piece through promotionAsk (Chess960).
//
// Dragging: the piece "sticks" to the pointer, the move goes to the square under it on release. Released on the same square
// (or just clicked), the piece stays selected and the move can be finished by clicking a square. The selection is tied to the position:
// after the opponent's reply or a new puzzle the old selection does not apply.
// Appearance is config/boardAppearance.ts (the player's localStorage), sounds are services/soundEngine. Moves are checked by
// chess.js, and whether a move is correct is decided by the parent (onMove gives UCI). A shared board for PuzzlesPage, trainers and lessons
// (learn/*, trainers/*, repertoire/*, chess960/*, study/*, guess/*, tools/*).
// PuzzleBoard draws pieces, highlights, arrows and hints and accepts a move (dragging, clicks, promotion choice).
// On the main board shell (board/MainBoardLayout.tsx, task 48.40) the page passes sidePx: the board takes that side and
// the game board's look. Otherwise its side is the width its page gives it, but never more than the free window height
// (useBoardHeightFit): the whole board and the controls under it stay on screen without scrolling (owner rule for board
// screens). Within that room the
// board takes the largest grid of squares of whole device pixels (ui/boardGeometry.ts, the room measured by
// hooks/useBoardRoom.ts): a side the page decides is a fraction of a device pixel a square, which the browser paints a
// pixel apart (owner, 25.12.2026).
// Screen readers: every square is a button named by its piece (squareLabel), the board plays from the keyboard
// (useBoardKeyboard), and the move that led to the shown position is read out (MoveAnnouncer, task 49.6) - the same
// move that sounds, found by playedMove.

import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import type {PointerEvent as ReactPointerEvent} from 'react';
import {Chess} from 'chess.js';
import type {Move} from 'chess.js';
import {useI18n} from '../../i18n';
import type {MessageKey} from '../../i18n';
import {useDialogFocus} from '../ui/useDialogFocus';
import {resolveMoveSound, soundEngine} from '../../services/soundEngine';
import {AnnotationsOverlay, useBoardAnnotations} from '../chessboard/annotations';
import {useBoardKeyboard} from '../chessboard/hooks/useBoardKeyboard';
import {BOARD_MIN_SIDE_PX, useBoardHeightFit} from '../chessboard/hooks/useBoardHeightFit';
import {squareLabel, pieceName} from '../../services/a11y/speech';
import {MoveAnnouncer} from '../chessboard/BoardSpeech';
import type {Translate, BoardPiece} from '../../services/a11y/speech';
import {
    lastMoveColor,
    getHarmoniousPieceStyle,
    getPieceSvgUrl,
    getSavedBoardThemeKey,
    getSavedPieceSetKey,
    boardThemeOf,
} from '../../config/boardAppearance';
import {BoardTextureLayer} from '../chessboard/BoardTextureLayer';
import {DragGhost} from '../chessboard/DragGhost';
import {SquareCoordinates} from '../chessboard/SquareCoordinates';
import {framedSquaresStyle, squareGridIn} from '../ui/boardGeometry';
import {BOARD_ROOM_STYLE, useBoardRoom} from '../../hooks/useBoardRoom';
import {useDevicePixelRatio} from '../../hooks/useDevicePixelRatio';
import {boardAxes, FILES, isDarkSquare, moveTargets} from '../chessboard/boardUtils';
import {SQUARE_TINT_CLASS} from '../ui/squareMarks';
import {VERDICT_GLYPH} from '../ui/AnswerMark';

/** Pieces offered on promotion, in display order. */
const PROMOTIONS = ['q', 'r', 'b', 'n'] as const;
/** Pointer travel after which a press counts as a drag, not a click. */
const DRAG_THRESHOLD_PX = 4;
/** The squares' border (border), CSS px; ui/boardGeometry.ts rounds it to whole device pixels. */
const SQUARES_BORDER_PX = 1;

interface Props {
    fen: string;
    orientation: 'white' | 'black';
    /** Whether moving is allowed (the solver's side and their turn). */
    interactive: boolean;
    lastMove?: { from: string; to: string } | null;
    /** Hint: the piece's square and, after the second hint, the move's square. */
    hint?: { from: string; to: string | null } | null;
    /** Mark of the move result on a square. */
    mark?: { square: string; ok: boolean } | null;
    onMove: (uci: string) => void;
    /** Square selection instead of a move (defence exercises 13.6: "show the threat"). */
    onSquare?: (square: string) => void;
    /**
     * A promotion the page assembled from clicks (onSquare - Chess960, whose rules the board does not know; task 45.19,
     * E-9): the board asks which piece and sends the whole move through onMove; closed without a choice, it calls
     * onPromotionCancel.
     */
    promotionAsk?: { from: string; to: string } | null;
    onPromotionCancel?: () => void;
    /** Arrows over the board (school lessons, task 14.1). */
    arrows?: BoardArrow[];
    /** Highlighted squares. */
    highlights?: string[];
    /** Dark highlight (a session with a trainer, task 17.3). */
    darkHighlights?: string[];
    /** "Ghost" piece: semi-transparent, shows where the piece can stand. */
    ghost?: { square: string; piece: string } | null;
    /** ABC stars (task 14.5): squares that must be passed through; on a square with a piece, a star in the corner. */
    stars?: string[];
    /** Move and wrong-solution sounds, as on the main board (on by default; the toggle is shared). */
    sound?: boolean;
    /**
     * The board of the main board shell (board/MainBoardLayout.tsx, task 48.40): drawn at this side (useMainBoardSide)
     * with the game board's look - the theme's frame, rounded corners and shadow, coordinates on the edge squares,
     * the pieces' margin - instead of filling the width its page gives it.
     */
    sidePx?: number;
}

/** Arrow over the board: from and to are squares, color is green by default. */
export interface BoardArrow {
    from: string;
    to: string;
    color?: 'green' | 'red' | 'blue' | 'yellow';
}

/** Arrow colour by name (rgba with transparency so as not to hide pieces). */
const ARROW_COLORS: Record<NonNullable<BoardArrow['color']>, string> = {
    green: 'rgba(22, 163, 74, 0.85)',
    red: 'rgba(220, 38, 38, 0.85)',
    blue: 'rgba(37, 99, 235, 0.85)',
    yellow: 'rgba(234, 179, 8, 0.9)',
};

/** Dragging: the start square, the press point and the current point; moved says whether DRAG_THRESHOLD_PX was passed. */
interface Drag {
    from: string;
    startX: number;
    startY: number;
    x: number;
    y: number;
    moved: boolean;
}

/** Centre of a square in 0..8 coordinates taking board orientation into account. */
function squareCenter(square: string, orientation: 'white' | 'black'): [number, number] {
    const file = FILES.indexOf(square[0]);
    const rank = Number(square[1]) - 1;
    return orientation === 'white' ? [file + 0.5, 7 - rank + 0.5] : [7 - file + 0.5, rank + 0.5];
}

/** Triangle of the arrowhead at the destination square. */
function arrowHead(x1: number, y1: number, x2: number, y2: number): string {
    const length = Math.hypot(x2 - x1, y2 - y1) || 1;
    const ux = (x2 - x1) / length;
    const uy = (y2 - y1) / length;
    const tipX = x2 - ux * 0.15;
    const tipY = y2 - uy * 0.15;
    const baseX = tipX - ux * 0.4;
    const baseY = tipY - uy * 0.4;
    return `${tipX},${tipY} ${baseX - uy * 0.22},${baseY + ux * 0.22} ${baseX + uy * 0.22},${baseY - ux * 0.22}`;
}

/** Board square under a screen point (by the data-square attribute). */
function squareAt(x: number, y: number): string | null {
    const elements = typeof document.elementsFromPoint === 'function' ? document.elementsFromPoint(x, y) : [];
    const cell = elements.find((el) => el instanceof HTMLElement && el.dataset.square);
    return cell instanceof HTMLElement ? cell.dataset.square ?? null : null;
}

/**
 * The move lastMove that turned the position before into fen, as chess.js gives it (piece, capture, check), or null: a
 * new puzzle or a jump to another step is not a move, nor is one chess.js cannot find (castling in a Chess960 position,
 * which reaches this board without castling rights: chess960/fen.ts).
 */
function playedMove(before: string, fen: string, lastMove: { from: string; to: string } | null | undefined): Move | null {
    if (before === fen || !lastMove) return null;
    const placement = fen.split(' ')[0];
    try {
        return new Chess(before).moves({square: lastMove.from as never, verbose: true})
            .find((m) => m.to === lastMove.to && m.after.split(' ')[0] === placement) ?? null;
    } catch {
        // The previous position cannot be parsed: no move to sound or read out.
        return null;
    }
}

export function PuzzleBoard({
    fen, orientation, interactive, lastMove, hint, mark, onMove, onSquare, promotionAsk = null, onPromotionCancel,
    arrows = [], highlights = [], darkHighlights = [], ghost = null, stars = [], sound = true, sidePx,
}: Props) {
    const {t} = useI18n();
    const [selection, setSelection] = useState<{ square: string; fen: string } | null>(null);
    // The choice belongs to the position it was opened on (task 45.19, E-6): a new puzzle closes it, so a click in an
    // old chooser can never send the previous puzzle's move.
    const [promotionState, setPromotion] = useState<{ from: string; to: string; fen: string } | null>(null);
    const promotion = (promotionState && promotionState.fen === fen ? promotionState : null) ?? promotionAsk;
    // The promotion choice is a dialog: focus on its pieces, Tab among them, back to the board after (task 48.8).
    const promotionDialog = useRef<HTMLDivElement>(null);
    const closePromotion = () => {
        setPromotion(null);
        if (promotionAsk) onPromotionCancel?.();
    };
    useDialogFocus(promotionDialog, promotion !== null);
    const [drag, setDrag] = useState<Drag | null>(null);
    // The position editor (16.4) also shows an unfinished setup (without kings), which chess.js takes without validation.
    const game = useMemo(() => {
        try {
            return new Chess(fen);
        } catch {
            return new Chess(fen, {skipValidation: true});
        }
    }, [fen]);
    const selected = selection && selection.fen === fen && interactive && !onSquare ? selection.square : null;
    const themeKey = getSavedBoardThemeKey();
    const pieceSet = getSavedPieceSetKey();
    const theme = boardThemeOf(themeKey);
    const {ranks, files} = boardAxes(orientation === 'black');
    const targets = useMemo(() => (selected ? moveTargets(game, selected) : new Set<string>()), [game, selected]);

    // The move that led to the shown position (one's own move, the opponent's reply, a lesson move): it sounds and is read
    // out to screen readers. A new puzzle or a jump to another step is not a move: silence. Worked out when fen changes,
    // from the position before it (React's way to adjust state when a prop changes); the sound plays once per move, so
    // turning the sound on later (sound={explorer.active}) does not replay the last one.
    const [shown, setShown] = useState<{ fen: string; move: Move | null }>({fen, move: null});
    if (shown.fen !== fen) setShown({fen, move: playedMove(shown.fen, fen, lastMove)});
    const lastSounded = useRef<Move | null>(null);
    useEffect(() => {
        const move = shown.move;
        if (move === lastSounded.current) return;
        lastSounded.current = move;
        if (sound && move) soundEngine.play(resolveMoveSound(move.san));
    }, [shown, sound]);
    const wrongMark = mark && !mark.ok ? mark.square : null;
    useEffect(() => {
        if (sound && wrongMark) soundEngine.play('illegal');
    }, [wrongMark, sound]);

    const select = (square: string | null) => setSelection(square ? {square, fen} : null);

    const ownPiece = (square: string) => {
        const piece = game.get(square as never);
        return Boolean(piece && piece.color === game.turn());
    };

    /** Move from -> to if it is legal; promotion goes through a piece choice. Returns whether a move was made. */
    const attempt = useCallback((from: string, to: string): boolean => {
        const candidates = game.moves({square: from as never, verbose: true}).filter((m) => m.to === to);
        if (candidates.length === 0) return false;
        setSelection(null);
        if (candidates.some((m) => m.promotion)) {
            setPromotion({from, to, fen});
            return true;
        }
        onMove(`${from}${to}`);
        return true;
    }, [game, fen, onMove]);

    const click = (square: string) => {
        if (!interactive || promotion) return;
        if (onSquare) {
            onSquare(square);
            return;
        }
        if (selected && selected !== square && attempt(selected, square)) return;
        select(ownPiece(square) ? square : null);
    };

    // Accessibility (task 26.3): on a board where moves are made, squares are buttons with a label ("e4, white knight"), arrows and
    // Enter/Space (like a click): a hook shared with the main board.
    const boardKeys = useBoardKeyboard(`${files[0]}${ranks[0]}`, orientation === 'black', click);

    const pointerDown = (square: string, event: ReactPointerEvent) => {
        if (!interactive || promotion || onSquare) return;
        if (event.pointerType === 'mouse' && event.button !== 0) return;
        if (!ownPiece(square)) return;  // someone else's piece or an empty square is a click (a capture, cancelling the selection)
        event.preventDefault();         // no text selection and no browser image "ghost"
        select(square);
        setDrag({from: square, startX: event.clientX, startY: event.clientY, x: event.clientX, y: event.clientY, moved: false});
    };

    useEffect(() => {
        if (!drag) return;
        const move = (event: PointerEvent) => {
            setDrag((current) => current && {
                ...current, x: event.clientX, y: event.clientY,
                moved: current.moved || Math.hypot(event.clientX - current.startX, event.clientY - current.startY) > DRAG_THRESHOLD_PX,
            });
        };
        const up = (event: PointerEvent) => {
            const from = drag.from;
            const target = squareAt(event.clientX, event.clientY);
            setDrag(null);
            // Released on another square: a move; on the same one or off the board, the piece stays selected (a click).
            if (target && target !== from) attempt(from, target);
        };
        const cancel = () => setDrag(null);
        window.addEventListener('pointermove', move);
        window.addEventListener('pointerup', up);
        window.addEventListener('pointercancel', cancel);
        return () => {
            window.removeEventListener('pointermove', move);
            window.removeEventListener('pointerup', up);
            window.removeEventListener('pointercancel', cancel);
        };
    }, [drag?.from, attempt]); // eslint-disable-line react-hooks/exhaustive-deps -- listeners live for one drag

    // The position changed in the middle of a drag (the opponent's reply, a new puzzle): the drag is cancelled.
    useEffect(() => setDrag(null), [fen, interactive]);

    const dragged = drag?.moved ? game.get(drag.from as never) : null;
    // The solver's right-button marks (task B.1): calculating variations in a puzzle; a new position clears them.
    const notes = useBoardAnnotations(fen);
    const [heightFit, boardRef] = useBoardHeightFit();
    const devicePixelRatio = useDevicePixelRatio();
    const [roomRef, roomPx] = useBoardRoom();
    const maxSide = heightFit === null ? null : Math.max(heightFit, BOARD_MIN_SIDE_PX);
    // The board in its room on whole device pixels; until the room is measured it fills the room as before.
    const squares = roomPx === null ? null
        : squareGridIn(maxSide === null ? roomPx : Math.min(roomPx, maxSide), devicePixelRatio, SQUARES_BORDER_PX);
    // On the main board shell (task 48.40) the side is given and the look is the game board's (see the sidePx prop).
    const main = sidePx !== undefined;

    const boardBox = (
        <div ref={main ? undefined : boardRef}
             style={main ? {width: sidePx, height: sidePx, backgroundColor: theme.border}
                 : squares ? {width: squares.outer, height: squares.outer} : maxSide === null ? undefined : {maxWidth: maxSide}}
             className={main ? 'relative select-none touch-none rounded-xl shadow-heavy'
                 : `relative mx-auto select-none touch-none ${squares ? '' : 'w-full aspect-square'}`}
             data-testid="puzzle-board" data-main-board={main ? 'true' : undefined}
             onPointerDown={notes.handlers.onPointerDown} onPointerUp={notes.handlers.onPointerUp}
             onContextMenu={(event) => event.preventDefault()}>
            {main && <BoardTextureLayer theme={theme} where="frame"/>}
            <div className={main ? 'grid grid-cols-8 grid-rows-8 w-full h-full relative z-10 rounded-xl overflow-hidden'
                     : `grid grid-cols-8 grid-rows-8 border border-black/60 rounded-[2px] overflow-hidden ${squares ? '' : 'w-full h-full'}`}
                 style={!main && squares ? framedSquaresStyle(squares) : undefined}
                 role="group" aria-label={t('a11y.board')}>
                {ranks.map((rank) => files.map((file) => {
                    const square = `${file}${rank}`;
                    const piece = game.get(square as never);
                    const dark = isDarkSquare(`${file}${rank}`);
                    const isLast = lastMove && (lastMove.from === square || lastMove.to === square);
                    const isHint = hint && (hint.from === square || hint.to === square);
                    const lifted = Boolean(drag?.moved && drag.from === square);
                    const grabbable = interactive && !onSquare && !promotion && piece && piece.color === game.turn();
                    return (
                        <div key={square} data-square={square} onClick={() => click(square)}
                             {...(interactive ? boardKeys.squareProps(square) : {})}
                             aria-pressed={interactive ? selected === square : undefined}
                             aria-label={squareLabel(square, piece || null, t as Translate)}
                             onPointerDown={(event) => pointerDown(square, event)}
                             style={{backgroundColor: dark ? theme.dark : theme.light}}
                             className={`board-square relative flex items-center justify-center ${interactive ? 'cursor-pointer' : ''} ${grabbable ? 'cursor-grab' : ''}`}>
                            <BoardTextureLayer theme={theme} where="square" isDark={dark}/>
                            {isLast && <div className="absolute inset-0 pointer-events-none" style={{backgroundColor: lastMoveColor(theme)}}/>}
                            {darkHighlights.includes(square) && (
                                <div data-testid={`board-dark-${square}`} className="absolute inset-0 bg-stone-900/55 pointer-events-none"/>
                            )}
                            {highlights.includes(square) && (
                                <div data-testid={`board-highlight-${square}`}
                                     className={`${SQUARE_TINT_CLASS} pointer-events-none`}/>
                            )}
                            {stars.includes(square) && (
                                <span data-testid={`board-star-${square}`} aria-hidden="true"
                                      className={`absolute pointer-events-none text-yellow-400 drop-shadow-[0_1px_1px_rgba(0,0,0,0.8)] leading-none ${piece ? 'top-0.5 right-1 text-sm' : 'text-3xl'}`}>★</span>
                            )}
                            {ghost?.square === square && !piece && (
                                <img loading="eager" src={getPieceSvgUrl(pieceSet, ghost.piece[0] as 'w' | 'b', ghost.piece[1].toLowerCase())}
                                     alt="" aria-hidden="true" data-testid={`board-ghost-${square}`} draggable={false}
                                     className="absolute inset-0 w-full h-full object-contain opacity-40 pointer-events-none"/>
                            )}
                            {selected === square && <div className="absolute inset-0 bg-amber-400/50 pointer-events-none"/>}
                            {isHint && (
                                <div data-testid={`puzzle-hint-${square}`}
                                     className="absolute inset-0 ring-4 ring-inset ring-sky-400/90 pointer-events-none"/>
                            )}
                            {targets.has(square) && (
                                <div data-testid={`puzzle-target-${square}`}
                                     className="absolute w-1/4 h-1/4 rounded-full bg-black/25 pointer-events-none z-10"/>
                            )}
                            {piece && (
                                <img loading="eager" src={getPieceSvgUrl(pieceSet, piece.color, piece.type)} alt={pieceName(piece as BoardPiece, t as Translate)} data-piece={`${piece.color}${piece.type}`}
                                     draggable={false}
                                     className={`w-full h-full object-contain pointer-events-none relative ${main ? 'p-[1.5%]' : ''} ${lifted ? 'opacity-30' : ''}`}
                                     style={getHarmoniousPieceStyle(pieceSet, themeKey, piece.color)}/>
                            )}
                            {main && <SquareCoordinates file={file} rank={rank} files={files} ranks={ranks} isDark={dark}
                                                        theme={theme}/>}
                            {mark?.square === square && (
                                <span data-testid={mark.ok ? 'puzzle-mark-ok' : 'puzzle-mark-wrong'}
                                      className={`absolute top-0.5 right-0.5 w-5 h-5 rounded-full text-[12px] leading-5 text-center font-bold text-white z-20 ${mark.ok ? 'bg-emerald-600' : 'bg-rose-600'}`}>
                                    {VERDICT_GLYPH[mark.ok ? 'right' : 'wrong']}
                                </span>
                            )}
                        </div>
                    );
                }))}
            </div>
            {arrows.length > 0 && (
                <svg viewBox="0 0 8 8" className="absolute inset-0 w-full h-full pointer-events-none z-20"
                     data-testid="board-arrows" aria-hidden="true">
                    {arrows.map((arrow, i) => {
                        const [x1, y1] = squareCenter(arrow.from, orientation);
                        const [x2, y2] = squareCenter(arrow.to, orientation);
                        const length = Math.hypot(x2 - x1, y2 - y1) || 1;
                        // The arrow ends a little before the square centre so that the arrowhead does not cover the piece.
                        const ex = x2 - ((x2 - x1) / length) * 0.3;
                        const ey = y2 - ((y2 - y1) / length) * 0.3;
                        const color = ARROW_COLORS[arrow.color ?? 'green'];
                        return (
                            <g key={`${arrow.from}${arrow.to}${i}`} data-testid={`board-arrow-${arrow.from}${arrow.to}`}>
                                <line x1={x1} y1={y1} x2={ex} y2={ey} stroke={color} strokeWidth={0.16} strokeLinecap="round"/>
                                <polygon points={arrowHead(x1, y1, x2, y2)} fill={color}/>
                            </g>
                        );
                    })}
                </svg>
            )}
            {/* On the main board the dragged piece is the game board's ghost, one square of this board (task 48.40). The
                piece set's style sizes the picture in percent: inside the ghost that is a share of the square, as on the
                board. Put straight on the fixed picture it overrode the square's width with a share of the window - the
                king grew to most of the screen (owner, 28.12.2026). */}
            {drag && dragged && main && (
                <DragGhost x={drag.x} y={drag.y} squarePx={sidePx / 8}>
                    <div className="w-full h-full flex items-center justify-center" data-testid="puzzle-drag-piece">
                        <img loading="eager" src={getPieceSvgUrl(pieceSet, dragged.color, dragged.type)} alt="" aria-hidden="true"
                             draggable={false} className="object-contain"
                             style={getHarmoniousPieceStyle(pieceSet, themeKey, dragged.color)}/>
                    </div>
                </DragGhost>
            )}
            {drag && dragged && !main && (
                <img loading="eager" src={getPieceSvgUrl(pieceSet, dragged.color, dragged.type)} alt="" aria-hidden="true" draggable={false}
                     data-testid="puzzle-drag-piece"
                     className="fixed w-[12%] max-w-[90px] aspect-square object-contain pointer-events-none z-50 -translate-x-1/2 -translate-y-1/2"
                     style={{left: drag.x, top: drag.y, ...getHarmoniousPieceStyle(pieceSet, themeKey, dragged.color)}}/>
            )}
            <AnnotationsOverlay arrows={notes.arrows} squares={notes.squares} flipped={orientation === 'black'}
                                idPrefix="puzzle-notes"/>
            {promotion && (
                // The choice can be cancelled (task 45.19): Esc, a click beside the pieces or the cross take the move back,
                // as on the main board's promotion dialog.
                <div ref={promotionDialog} className="absolute inset-0 bg-black/60 flex items-center justify-center z-30" role="dialog"
                     aria-label={t('puzzles.promotion')} data-testid="puzzle-promotion"
                     onClick={(event) => {
                         if (event.target === event.currentTarget) closePromotion();
                     }}
                     onKeyDown={(event) => {
                         if (event.key === 'Escape') {
                             event.stopPropagation();
                             closePromotion();
                         }
                     }}>
                    <div className="relative flex gap-2 bg-acacia-dark p-3 rounded-md border border-amber-600">
                        {PROMOTIONS.map((type) => (
                            <button key={type} type="button" data-testid={`puzzle-promote-${type}`}
                                    onClick={() => {
                                        onMove(`${promotion.from}${promotion.to}${type}`);
                                        setPromotion(null);
                                    }}
                                    className="w-14 h-14 bg-boxwood/80 rounded hover:bg-boxwood cursor-pointer">
                                <img loading="eager" src={getPieceSvgUrl(pieceSet, game.turn(), type)}
                                     alt={t(`a11y.piece.${game.turn()}${type}` as MessageKey)}
                                     className="w-full h-full"/>
                            </button>
                        ))}
                        <button type="button" onClick={() => closePromotion()} data-testid="puzzle-promote-cancel"
                                aria-label={t('common.cancel')} title={t('common.cancelEsc')}
                                className="absolute -top-2 -right-2 w-6 h-6 rounded-full bg-black/80 text-boxwood-light text-sm leading-none cursor-pointer">
                            ×
                        </button>
                    </div>
                </div>
            )}
            <MoveAnnouncer lastMove={shown.move} testId="puzzle-move-announcer"/>
        </div>
    );
    return main ? boardBox : <div ref={roomRef} className="w-full" style={BOARD_ROOM_STYLE}>{boardBox}</div>;
}
