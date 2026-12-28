// --- FILE: frontend/src/components/chessboard/BoardResizeCorner.tsx ---
// The handle that stretches the main board by its corner and the size readout shown while it is dragged (moved out of
// Chessboard.tsx in task 48.40, so the game board and the main board shell of the other board screens share it). The
// handlers and the side come from useMainBoardSide (useBoardSize); the parent box is the board's own box (relative,
// group/board), so the handle sits just outside the board's bottom-right corner.

import type {MouseEvent as ReactMouseEvent, PointerEvent as ReactPointerEvent} from 'react';
import {useI18n} from '../../i18n';

export interface BoardResizeCornerProps {
    sidePx: number;
    isResizing: boolean;
    onPointerDown: (e: ReactPointerEvent) => void;
    onDoubleClick: (e: ReactMouseEvent) => void;
}

/** The size readout while resizing and the corner handle (see the file header). */
export function BoardResizeCorner({sidePx, isResizing, onPointerDown, onDoubleClick}: BoardResizeCornerProps) {
    const {t} = useI18n();
    return (
        <>
            {isResizing && (
                <div
                    className="absolute bottom-5 right-5 z-40 px-2.5 py-1 rounded bg-black/85 border border-amber-500/60 text-amber-300 font-mono text-xs font-bold shadow-lg pointer-events-none">
                    {Math.round(sidePx)} × {Math.round(sidePx)} px
                </div>
            )}

            <div
                onPointerDown={onPointerDown}
                onDoubleClick={onDoubleClick}
                title={t('hall.resizeHint')}
                // Just outside the board's corner, not over the corner square: there it caught the press meant for
                // the piece on that square (production 06.12.2026, a 280 px board). Hidden on touch screens, where the
                // board already fits the screen and a finger on the corner should take the piece.
                className={`absolute -bottom-2.5 -right-2.5 w-5 h-5 z-40 cursor-nwse-resize flex items-center justify-center rounded-full bg-black/60 transition-opacity [@media(pointer:coarse)]:hidden ${
                    isResizing
                        ? 'opacity-100 text-amber-400'
                        : 'opacity-50 group-hover/board:opacity-90 hover:opacity-100! text-amber-200/80 hover:text-amber-300'
                }`}
            >
                <svg
                    viewBox="0 0 16 16"
                    className="w-3.5 h-3.5 drop-shadow-[0_1px_2px_rgba(0,0,0,0.9)]"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                >
                    <line x1="14" y1="4" x2="4" y2="14"/>
                    <line x1="14" y1="9" x2="9" y2="14"/>
                    <line x1="14" y1="14" x2="14" y2="14"/>
                </svg>
            </div>
        </>
    );
}
