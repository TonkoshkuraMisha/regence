// --- FILE: frontend/src/components/chessboard/AuxBoard.tsx ---
// Auxiliary board (task 11.4): a copy of the game position where the player plays out variations for both sides
// while the opponent is thinking. It does not affect the game; "To game position" restores the current position. Opened from the
// coach panel (CoachPanel), so only in a game against a bot and on the free board. Everything is computed in the browser
// (chess.js), the server is not involved. As wide as its column, on squares of whole device pixels (ui/boardGeometry.ts,
// the room measured by hooks/useBoardRoom.ts): a side the column decides is a fraction of a device pixel a square, which
// the browser paints a pixel apart.

import {useEffect, useRef, useState} from 'react';
import type {PointerEvent as ReactPointerEvent, ReactNode} from 'react';
import {useI18n} from '../../i18n';
import {boardAxes, isDarkSquare, moveTargets} from './boardUtils';
import type {PromotionPiece} from './boardUtils';
import {PromotionDialog} from './PromotionDialog';
import {rulesForFen} from './rules';
import type {PendingPromotion} from './types';
import {XrayOverlay} from '../xray/XrayOverlay';
import {useBoardKeyboard} from './hooks/useBoardKeyboard';
import {squareLabel} from '../../services/a11y/speech';
import type {Translate} from '../../services/a11y/speech';
import type {XrayMode} from '../xray/useXraySettings';
import {framedSquaresStyle, squareGridIn} from '../ui/boardGeometry';
import {BOARD_ROOM_STYLE, useBoardRoom} from '../../hooks/useBoardRoom';
import {useDevicePixelRatio} from '../../hooks/useDevicePixelRatio';

interface Props {
    /** Current game position. */
    fen: string;
    flipped: boolean;
    lightColor: string;
    darkColor: string;
    renderPiece: (piece: { type: string; color: string }) => ReactNode;
    onClose: () => void;
    /** X-ray modes of the main board (task B.5); not passed means no layer (x-ray is unavailable in this game). */
    xrayModes?: Set<XrayMode>;
    /** "Show for the opponent": x-ray for the side that is not to move on the auxiliary board. */
    xrayForOpponent?: boolean;
}

/** Square of the auxiliary board under a screen point. */
function auxSquareAt(x: number, y: number): string | null {
    const elements = typeof document.elementsFromPoint === 'function' ? document.elementsFromPoint(x, y) : [];
    const cell = elements.find((el) => el instanceof HTMLElement && el.dataset.auxSquare);
    return cell instanceof HTMLElement ? cell.dataset.auxSquare ?? null : null;
}

interface Drag {
    from: string;
    startX: number;
    startY: number;
    x: number;
    y: number;
    moved: boolean;
}

// Pointer travel after which a press counts as a drag rather than a click on a piece.
const DRAG_THRESHOLD_PX = 4;
/** The squares' border (border), CSS px; ui/boardGeometry.ts rounds it to whole device pixels. */
const AUX_SQUARES_BORDER_PX = 1;

/**
 * Auxiliary board. Takes the game position (fen) once: on opening and on the "To game position" button;
 * afterwards game moves do not move it, so the variation being studied is not lost.
 */
export function AuxBoard({fen, flipped, lightColor, darkColor, renderPiece, onClose, xrayModes, xrayForOpponent = false}: Props) {
    const {t} = useI18n();
    // Position the analysis started from and the moves played on the board (SAN): the board is rebuilt from them.
    const [sourceFen, setSourceFen] = useState(fen);
    const [moves, setMoves] = useState<string[]>([]);
    const [selected, setSelected] = useState<string | null>(null);
    // A pawn promotion waits for a piece choice (it used to be always a queen, so underpromotion could not be played).
    const [promotion, setPromotion] = useState<PendingPromotion | null>(null);
    // Piece dragging (task B.5): as on the main board, the move goes to the square under the pointer on release.
    const [drag, setDrag] = useState<Drag | null>(null);

    // The game's rules at its position: a Fischer game's Shredder-FEN gets the Chess960 rules (task 48.35).
    const board = rulesForFen(sourceFen);
    for (const san of moves) board.move(san);

    const {ranks, files} = boardAxes(flipped);
    const targets = selected ? moveTargets(board, selected) : new Set<string>();

    const resetTo = (nextFen: string) => {
        setSourceFen(nextFen);
        setMoves([]);
        setSelected(null);
        setPromotion(null);
    };

    const play = (from: string, to: string, piece?: PromotionPiece) => {
        const move = board.move({from, to, promotion: piece});
        setMoves([...moves, move.san]);
        setSelected(null);
        setPromotion(null);
    };

    const click = (square: string) => {
        if (selected && targets.has(square)) {
            const isPromotion = board.moves({square: selected as never, verbose: true})
                .some((m) => m.to === square && m.promotion);
            if (isPromotion) setPromotion({from: selected, to: square, color: board.turn()});
            else play(selected, square);
            return;
        }
        const piece = board.get(square as never);
        setSelected(piece && piece.color === board.turn() ? square : null);
    };
    // The squares are buttons for the keyboard and screen readers, as on the main and the puzzle board (task 48.14).
    const boardKeys = useBoardKeyboard(`${files[0]}${ranks[0]}`, flipped, click);

    /** Move from -> to if it is legal; promotion goes through a piece choice. */
    const attempt = (from: string, to: string) => {
        const candidates = board.moves({square: from as never, verbose: true}).filter((m) => m.to === to);
        if (candidates.length === 0) return;
        if (candidates.some((m) => m.promotion)) setPromotion({from, to, color: board.turn()});
        else play(from, to);
    };

    const pointerDown = (square: string, event: ReactPointerEvent) => {
        if (event.pointerType === 'mouse' && event.button !== 0) return;
        const piece = board.get(square as never);
        if (!piece || piece.color !== board.turn() || promotion) return;
        setSelected(square);
        setDrag({from: square, startX: event.clientX, startY: event.clientY, x: event.clientX, y: event.clientY, moved: false});
    };

    // While a piece is being dragged, movement and release are caught on window: the pointer may leave the board edge. The
    // subscription is renewed with every drag change (each pointer move) and reaches the latest attempt through a ref, so
    // the release always plays on the current board (task 44.10: no effect without a dependency list).
    const attemptRef = useRef(attempt);
    attemptRef.current = attempt;
    useEffect(() => {
        if (!drag) return;
        const move = (event: PointerEvent) => setDrag((current) => current && {
            ...current, x: event.clientX, y: event.clientY,
            moved: current.moved || Math.hypot(event.clientX - current.startX, event.clientY - current.startY) > DRAG_THRESHOLD_PX,
        });
        const up = (event: PointerEvent) => {
            const target = auxSquareAt(event.clientX, event.clientY);
            if (drag.moved && target && target !== drag.from) attemptRef.current(drag.from, target);
            setDrag(null);
        };
        window.addEventListener('pointermove', move);
        window.addEventListener('pointerup', up);
        window.addEventListener('pointercancel', up);
        return () => {
            window.removeEventListener('pointermove', move);
            window.removeEventListener('pointerup', up);
            window.removeEventListener('pointercancel', up);
        };
    }, [drag]);

    const dragged = drag?.moved ? board.get(drag.from as never) : null;
    const devicePixelRatio = useDevicePixelRatio();
    const [roomRef, roomPx] = useBoardRoom();
    const squares = roomPx === null ? null : squareGridIn(roomPx, devicePixelRatio, AUX_SQUARES_BORDER_PX);
    // X-ray side: usually the one to move on this board; with "Show for the opponent" it is the opposite.
    const xraySide = board.turn() === (xrayForOpponent ? 'w' : 'b') ? 'b' : 'w';

    const undo = () => {
        setMoves(moves.slice(0, -1));
        setSelected(null);
        setPromotion(null);
    };

    return (
        <div className="flex flex-col gap-1.5" data-testid="aux-board">
            <div className="flex items-center justify-between">
                <span className="font-bold text-amber-400">{t('coachMode.auxTitle')}</span>
                <button type="button" onClick={onClose} data-testid="aux-close"
                        className="px-1.5 rounded bg-black/40 border border-amber-900/50 hover:border-amber-500 cursor-pointer">
                    {t('coachMode.auxClose')}
                </button>
            </div>
            <div ref={roomRef} style={BOARD_ROOM_STYLE}>
            <div className="relative" style={squares ? {width: squares.outer} : undefined}>
            <div className={`grid grid-cols-8 grid-rows-8 border border-black/60 rounded-[2px] overflow-hidden ${squares ? '' : 'w-full aspect-square'}`}
                 style={squares ? framedSquaresStyle(squares) : undefined}
                 role="group" aria-label={t('a11y.board')}>
                {ranks.map((rank) => files.map((file) => {
                    const square = `${file}${rank}`;
                    const piece = board.get(square as never);
                    const isDark = isDarkSquare(`${file}${rank}`);
                    return (
                        <div key={square} data-aux-square={square} onClick={() => click(square)}
                             {...boardKeys.squareProps(square)}
                             aria-pressed={selected === square}
                             aria-label={squareLabel(square, piece || null, t as Translate)}
                             onPointerDown={(event) => pointerDown(square, event)}
                             style={{backgroundColor: isDark ? darkColor : lightColor}}
                             className="relative flex items-center justify-center cursor-pointer">
                            {selected === square && <div className="absolute inset-0 bg-amber-400/50 pointer-events-none"/>}
                            {targets.has(square) && (
                                <div className="absolute w-1/4 h-1/4 rounded-full bg-black/30 pointer-events-none z-10"/>
                            )}
                            {piece && !(drag?.moved && drag.from === square) && renderPiece(piece)}
                        </div>
                    );
                }))}
            </div>
            {xrayModes && xrayModes.size > 0 && (
                <XrayOverlay fen={board.fen()} side={xraySide} modes={xrayModes} flipped={flipped}
                             selectedSquare={selected}/>
            )}
            {dragged && drag && (
                <div className="fixed w-10 h-10 pointer-events-none z-50 -translate-x-1/2 -translate-y-1/2"
                     data-testid="aux-drag-piece" style={{left: drag.x, top: drag.y}}>
                    {renderPiece(dragged)}
                </div>
            )}
            {promotion && (
                <PromotionDialog pendingPromotion={promotion} displayedFiles={files} displayedRanks={ranks}
                                 renderPieceSvg={renderPiece}
                                 onSelect={(piece) => play(promotion.from, promotion.to, piece)}
                                 onCancel={() => setPromotion(null)}/>
            )}
            </div>
            </div>
            <p className="text-[11px] text-boxwood/60">{t('coachMode.auxNote')}</p>
            {moves.length > 0 && <p className="font-mono text-[12px]" data-testid="aux-moves">{moves.join(' ')}</p>}
            <div className="flex gap-1.5">
                <button type="button" onClick={undo} disabled={moves.length === 0} data-testid="aux-undo"
                        className="px-2 py-0.5 rounded bg-black/40 border border-amber-900/50 hover:border-amber-500 disabled:opacity-40 cursor-pointer">
                    {t('coachMode.auxUndo')}
                </button>
                <button type="button" onClick={() => resetTo(fen)} data-testid="aux-reset"
                        disabled={moves.length === 0 && sourceFen === fen}
                        className="px-2 py-0.5 rounded bg-black/40 border border-amber-900/50 hover:border-amber-500 disabled:opacity-40 cursor-pointer">
                    {t('coachMode.auxReset')}
                </button>
            </div>
        </div>
    );
}
