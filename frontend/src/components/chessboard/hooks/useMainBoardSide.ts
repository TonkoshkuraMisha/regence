// --- FILE: frontend/src/components/chessboard/hooks/useMainBoardSide.ts ---
// The side of the main board in pixels (task 48.40): one rule for the game board (Chessboard.tsx) and for every other
// board screen in the main board shell (board/MainBoardLayout.tsx), so a puzzle, a test or a lesson is the same size as a
// game. The side the player chose (useBoardSize: saved, slider, stretching by the corner), no wider than the window
// (drawnBoardPx), no taller than the free height measured under the board (useBoardHeightFit), rounded down to squares of
// whole device pixels (ui/boardGeometry.ts) - a side the page computes is a fraction of a device pixel a square, which the
// browser paints a pixel apart.

import {useBoardHeightFit} from './useBoardHeightFit';
import {useBoardSize} from './useBoardSize';
import type {BoardSize} from './useBoardSize';
import {useDevicePixelRatio} from '../../../hooks/useDevicePixelRatio';
import {BOARD_WINDOW_MARGIN_PX, boardWidthRoomPx, drawnBoardPx, MIN_BOARD_SIZE, windowWidth} from '../boardUtils';
import {squareGridIn} from '../../ui/boardGeometry';

export interface MainBoardSide extends BoardSize {
    /** The side the board is drawn at, CSS px (a whole number of device pixels per square). */
    sidePx: number;
    /** Put on the board's box: the free height is measured from it. */
    measureRef: (el: HTMLElement | null) => void;
}

/**
 * The main board's drawn side and the ways the player changes it (see the file header). `besidePx` is the room something
 * beside the board takes in its row (the game viewer's evaluation bar): it is kept out of the row's width beside the side
 * columns (boardWidthRoomPx), so the right column never goes past the window's edge.
 */
export function useMainBoardSide(besidePx = 0): MainBoardSide {
    const [heightFitPx, measureRef] = useBoardHeightFit();
    const devicePixelRatio = useDevicePixelRatio();
    const size = useBoardSize();
    const drawn = drawnBoardPx(size.boardSize, windowWidth(), BOARD_WINDOW_MARGIN_PX, heightFitPx);
    const fitted = besidePx > 0 ? Math.min(drawn, Math.max(MIN_BOARD_SIZE, boardWidthRoomPx() - besidePx)) : drawn;
    const sidePx = squareGridIn(fitted, devicePixelRatio).outer;
    return {...size, sidePx, measureRef};
}
