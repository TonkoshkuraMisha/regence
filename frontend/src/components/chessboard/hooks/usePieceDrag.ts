// Dragging a piece with the pointer (task 48.13, step 24). While a piece is dragged, the pointer's movement and release
// are caught on window: a move updates the piece's "ghost" and the outlined square under the pointer, a release (or a
// cancelled pointer) ends the drag and reports the square it ended on. That square is the one whose element carries
// data-square under the pointer; when another layer covers the board there, it is found by the coordinates inside the
// board frame (squareAtPoint, flipped boards too). What a release means - a move, a premove or a tap - is the caller's.

import {useEffect, type Dispatch, type RefObject, type SetStateAction} from 'react';
import {BOARD_FRAME_PX, FILES} from '../boardUtils';

/** The piece being dragged, the pointer and the square under it. */
export interface PieceDrag {
    from: string;
    piece: { type: string; color: string };
    x: number;
    y: number;
    over?: string | null;
}

/** The ranks top to bottom as the board shows them (White at the bottom unless flipped). */
const RANKS_WHITE_BOTTOM = ['8', '7', '6', '5', '4', '3', '2', '1'];

/** The square at a page point by the board's box (its frame excluded); null outside the playing field. */
export function squareAtPoint(
    x: number, y: number, box: { left: number; top: number; width: number; height: number }, flipped: boolean,
): string | null {
    const width = box.width - BOARD_FRAME_PX * 2;
    const height = box.height - BOARD_FRAME_PX * 2;
    const dx = x - (box.left + BOARD_FRAME_PX);
    const dy = y - (box.top + BOARD_FRAME_PX);
    if (dx < 0 || dx > width || dy < 0 || dy > height) return null;
    const files = flipped ? [...FILES].reverse() : FILES;
    const ranks = flipped ? [...RANKS_WHITE_BOTTOM].reverse() : RANKS_WHITE_BOTTOM;
    const file = files[Math.floor((dx / width) * 8)];
    const rank = ranks[Math.floor((dy / height) * 8)];
    return file && rank ? `${file}${rank}` : null;
}

/** The square whose element (data-square) is under the page point, if any. */
export function squareUnderPointer(x: number, y: number): string | null {
    return document.elementsFromPoint?.(x, y)
        ?.find((el) => el.hasAttribute('data-square'))?.getAttribute('data-square') ?? null;
}

export interface PieceDragOptions {
    drag: PieceDrag | null;
    setDrag: Dispatch<SetStateAction<PieceDrag | null>>;
    /** The board's box, for the coordinates fallback. */
    boardRef: RefObject<HTMLElement | null>;
    flipped: boolean;
    /** The drag ended: the square it started on and the one it ended on (null - off the board). */
    onRelease: (from: string, target: string | null) => void;
}

export function usePieceDrag({drag, setDrag, boardRef, flipped, onRelease}: PieceDragOptions): void {
    useEffect(() => {
        if (!drag) return undefined;
        const move = (e: PointerEvent) => {
            const over = squareUnderPointer(e.clientX, e.clientY);
            setDrag((prev) => prev ? {...prev, x: e.clientX, y: e.clientY, over} : null);
        };
        const release = (e: PointerEvent) => {
            const box = boardRef.current?.getBoundingClientRect();
            const target = squareUnderPointer(e.clientX, e.clientY)
                ?? (box ? squareAtPoint(e.clientX, e.clientY, box, flipped) : null);
            onRelease(drag.from, target);
            setDrag(null);
        };
        window.addEventListener('pointermove', move);
        window.addEventListener('pointerup', release);
        window.addEventListener('pointercancel', release);
        return () => {
            window.removeEventListener('pointermove', move);
            window.removeEventListener('pointerup', release);
            window.removeEventListener('pointercancel', release);
        };
    }, [drag, flipped, onRelease, boardRef, setDrag]);
}
