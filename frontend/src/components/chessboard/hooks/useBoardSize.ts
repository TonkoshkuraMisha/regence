// --- FILE: frontend/src/components/chessboard/hooks/useBoardSize.ts ---
// The side of the game board in pixels and the ways the player changes it (moved out of Chessboard.tsx, task 48.13):
// - the starting side is the one the player set smaller by hand (boardUtils.savedBoardSize, localStorage), otherwise the
//   largest that fits in the window (fittedBoardSize); when the window changes the board both shrinks and grows back;
// - the size slider of the appearance menu (onBoardSizeChange) saves the side at once;
// - stretching the board by its corner: while dragging, movement is caught on window, the size changes by the average of
//   the shift along the two axes (between MIN_BOARD_SIZE and the window's maximum) and is saved at once; the cursor and the
//   text-selection ban are restored at the end; a double click returns the default side.
// The board itself still caps this side by the measured height (useBoardHeightFit) when it is drawn.

import {useEffect, useRef, useState} from 'react';
import type {MouseEvent as ReactMouseEvent, PointerEvent as ReactPointerEvent} from 'react';
import {
    MIN_BOARD_SIZE, fittedBoardSize, getDefaultBoardSize, getMaxViewportBoardSize, saveBoardSize, savedBoardSize,
} from '../boardUtils';

export interface BoardSize {
    boardSize: number;
    /** The corner is being dragged: the board drops its size transition and shows the resize hint. */
    isResizing: boolean;
    onBoardSizeChange: (size: number) => void;
    onResizePointerDown: (e: ReactPointerEvent) => void;
    onResizeDoubleClick: (e: ReactMouseEvent) => void;
}

/** The board side and its handlers (see the file header). */
export function useBoardSize(): BoardSize {
    const [boardSize, setBoardSize] = useState<number>(() => fittedBoardSize(savedBoardSize()));
    const [isResizing, setIsResizing] = useState(false);
    const resizeStartRef = useRef<{ startX: number; startY: number; startSize: number } | null>(null);

    useEffect(() => {
        const handleWindowResize = () => setBoardSize(fittedBoardSize(savedBoardSize()));
        window.addEventListener('resize', handleWindowResize);
        return () => window.removeEventListener('resize', handleWindowResize);
    }, []);

    useEffect(() => {
        if (!isResizing) return;

        const prevCursor = document.body.style.cursor;
        const prevUserSelect = document.body.style.userSelect;
        document.body.style.cursor = 'nwse-resize';
        document.body.style.userSelect = 'none';

        const handleResizeMove = (e: PointerEvent) => {
            if (!resizeStartRef.current) return;
            const {startX, startY, startSize} = resizeStartRef.current;
            const delta = Math.round((e.clientX - startX + e.clientY - startY) / 2);
            const dynamicMax = getMaxViewportBoardSize();
            const nextSize = Math.min(Math.max(startSize + delta, MIN_BOARD_SIZE), dynamicMax);
            setBoardSize(nextSize);
            saveBoardSize(nextSize, dynamicMax);
        };

        const handleResizeEnd = () => {
            setIsResizing(false);
            resizeStartRef.current = null;
        };

        window.addEventListener('pointermove', handleResizeMove);
        window.addEventListener('pointerup', handleResizeEnd);
        window.addEventListener('pointercancel', handleResizeEnd);

        return () => {
            document.body.style.cursor = prevCursor;
            document.body.style.userSelect = prevUserSelect;
            window.removeEventListener('pointermove', handleResizeMove);
            window.removeEventListener('pointerup', handleResizeEnd);
            window.removeEventListener('pointercancel', handleResizeEnd);
        };
    }, [isResizing]);

    const onBoardSizeChange = (size: number) => {
        setBoardSize(size);
        saveBoardSize(size);
    };

    const onResizePointerDown = (e: ReactPointerEvent) => {
        e.preventDefault();
        e.stopPropagation();
        resizeStartRef.current = {startX: e.clientX, startY: e.clientY, startSize: boardSize};
        setIsResizing(true);
    };

    const onResizeDoubleClick = (e: ReactMouseEvent) => {
        e.preventDefault();
        e.stopPropagation();
        const defaultSize = getDefaultBoardSize();
        setBoardSize(defaultSize);
        saveBoardSize(defaultSize);
    };

    return {boardSize, isResizing, onBoardSizeChange, onResizePointerDown, onResizeDoubleClick};
}
