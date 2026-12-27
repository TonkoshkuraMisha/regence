// --- FILE: frontend/src/components/ui/boardGeometry.ts ---
// The geometry of every chessboard on the screen it is drawn on. The page only offers a board its room; the board takes
// the largest grid of squares of whole device pixels that fits there, framed by whole device pixels (owner, 25.12.2026:
// "decouple drawing the boards from drawing the page"). A side that comes from the page - a computed width, "w-full" -
// is a fraction of a device pixel a square: 64.75 px on a 100 % screen, 81.6 at 125 %, 129.5 at 200 %. The browser paints
// such squares a pixel apart, so one rank or file stands a pixel taller or wider than its neighbours; on a small diagram
// (17 px squares) the eye sees it at once (owner, 24.12.2026, at 125 %). The ratio of device to CSS pixels comes from
// hooks/useDevicePixelRatio.ts, the room of a board that is as wide as its page from hooks/useBoardRoom.ts. A frame is
// drawn outside the squares (framedSquaresStyle), so however a browser rounds a border, the squares keep their size.
// Users: ui/MiniDiagram.tsx (diagramGeometry), Chessboard.tsx and GameViewer.tsx (from the side they compute),
// puzzles/PuzzleBoard.tsx, chessboard/AuxBoard.tsx, settings/ThemePreview.tsx, trainers/CoordinateGames.tsx and
// trainers/BoardPuzzleGames.tsx (from the measured room).

/** Floating-point slack: a product meant to be whole may come out a hair short (112 * 1.1 / 8 is 15.400000000000002). */
const EPSILON = 1e-9;
/** Chrome keeps a layout length in 1/64 px and drops the rest. */
const LAYOUT_UNITS_PER_PX = 64;
/**
 * Added (device px) to a length of whole device pixels that CSS px cannot hold exactly: 104 device px at 1.375 is
 * 75.6363... CSS px, which Chrome's float arithmetic can bring back as 103.99999 and cut to 103.984 - a square one pixel
 * short. A quarter of the 1/64 px is lost to the cut, never to the board.
 */
const LAYOUT_NUDGE_DEVICE_PX = 1 / 256;
/** A position diagram's frame before it is rounded to device pixels, CSS px: as wide as the browser draws a 1 px border. */
const DIAGRAM_FRAME_CSS_PX = 1;

/** A board's grid of squares, every square and the frame on whole device pixels. */
export interface SquareGrid {
    /** The side of all squares together (the grid's content box), CSS px. */
    side: number;
    /** The frame around the squares, CSS px: whole device pixels, 0 without a frame. */
    frame: number;
    /** The side of the whole board, frame included (side + 2 * frame), CSS px: the box it takes on the page. */
    outer: number;
    /** One square, device px. */
    squareDevicePx: number;
}

/** CSS px of a length of `devicePx` whole device pixels, nudged where CSS px cannot hold it exactly (see above). */
export function cssPxOfDevicePx(devicePx: number, ratio: number): number {
    const css = devicePx / ratio;
    return devicePx === 0 || Number.isInteger(css * LAYOUT_UNITS_PER_PX) ? css : (devicePx + LAYOUT_NUDGE_DEVICE_PX) / ratio;
}

/** Whole device pixels of a frame `frameCss` wide, as a browser draws a border: at least one where there is a frame. */
export function frameDevicePx(frameCss: number, ratio: number): number {
    return frameCss > 0 ? Math.max(1, Math.floor(frameCss * ratio + EPSILON)) : 0;
}

/** The grid of `count` squares a side that fills `roomDevicePx` device px with squares of whole device pixels. */
function gridOf(roomDevicePx: number, frame: number, ratio: number, count: number): SquareGrid {
    const squareDevicePx = Math.max(1, Math.floor(roomDevicePx / count + EPSILON));
    const side = cssPxOfDevicePx(squareDevicePx * count, ratio);
    const frameCss = cssPxOfDevicePx(frame, ratio);
    return {side, frame: frameCss, outer: side + 2 * frameCss, squareDevicePx};
}

/**
 * The largest board of `count` x `count` squares that fits in a room of `roomCss` CSS px, its frame (`frameCss` wide,
 * rounded to whole device pixels) inside the room: the big boards, whose page decides how much room they have. A room
 * too small for one device pixel a square still gets one.
 */
export function squareGridIn(roomCss: number, ratio: number, frameCss = 0, count = 8): SquareGrid {
    const frame = frameDevicePx(frameCss, ratio);
    return gridOf(roomCss * ratio - 2 * frame, frame, ratio, count);
}

/** The inline style of a framed board's grid. */
export interface FramedSquaresStyle {
    boxSizing: 'content-box';
    width: number;
    height: number;
    borderWidth: number;
}

/**
 * The style of a board's grid of `grid`: the squares take the width and the frame is drawn outside them (content-box),
 * so however a browser rounds the border, the squares keep their whole device pixels. Inside the width (border-box) the
 * rounding came out of the squares: Playwright's emulated 125 % raised the lesson board's 0.8 px frame to 1 px and every
 * square lost 0.05 px (CI of train 188, task 39.180).
 */
export function framedSquaresStyle(grid: SquareGrid): FramedSquaresStyle {
    return {boxSizing: 'content-box', width: grid.side, height: grid.side, borderWidth: grid.frame};
}

/**
 * The geometry of a position diagram (ui/MiniDiagram.tsx): the squares take at most `size` CSS px and the frame is drawn
 * outside them. At 125 % the 112 px diagram of a position card had squares of 13.75 CSS px, 17.19 device px, which
 * Chromium painted 15.7 to 17.9 px (owner, 24.12.2026).
 */
export function diagramGeometry(size: number, ratio: number): { side: number; frame: number } {
    const {side, frame} = gridOf(size * ratio, frameDevicePx(DIAGRAM_FRAME_CSS_PX, ratio), ratio, 8);
    return {side, frame};
}
