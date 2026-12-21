// --- FILE: frontend/src/components/chessboard/DragGhost.tsx ---
// The piece that follows the pointer while it is dragged (task 48.13, step 73, from Chessboard.tsx): one square in size,
// a little larger than the board's pieces, centred on the pointer, above everything and transparent to the pointer so
// the release reaches the square under it. The board decides what it holds (blindfold play hides a hidden piece) and
// where the pointer is (usePieceDrag).

import type {ReactNode} from 'react';

export interface DragGhostProps {
    /** The pointer's position in the window, px. */
    x: number;
    y: number;
    /** One square of the board as drawn, px. */
    squarePx: number;
    /** The dragged piece's picture, or nothing when it must not be seen. */
    children: ReactNode;
}

export function DragGhost({x, y, squarePx, children}: DragGhostProps) {
    return (
        <div
            data-testid="drag-ghost"
            className="fixed pointer-events-none z-50 scale-110"
            style={{
                left: `${x}px`,
                top: `${y}px`,
                width: `${squarePx}px`,
                height: `${squarePx}px`,
                transform: 'translate(-50%, -50%)'
            }}
        >
            {children}
        </div>
    );
}
