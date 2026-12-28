// Boards on whole device pixels (owner, 25.12.2026: "some ranks are stretched and some squeezed"). At Windows' 125 % a
// board that simply took the width its page gave it had squares of a fraction of a device pixel (85.25), which the
// browser paints a pixel apart. Now every board that takes its width from its page measures its room
// (hooks/useBoardRoom.ts) and lays out the largest grid of squares of whole device pixels in it (ui/boardGeometry.ts).
// jsdom lays nothing out, so the room comes from a fake ResizeObserver; the real layout is e2e/diagram-pixels.e2e.ts.

import {readdirSync, readFileSync} from 'node:fs';
import {join, relative, resolve} from 'node:path';
import {act, render, screen} from '@testing-library/react';
import {Chess} from 'chess.js';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {PuzzleBoard} from '../puzzles/PuzzleBoard';
import {AuxBoard} from '../chessboard/AuxBoard';
import {ThemePreview} from '../settings/ThemePreview';
import {CoordBoard} from '../trainers/CoordinateGames';
import {PlacementGame} from '../trainers/BoardPuzzleGames';
import {findPreset} from '../../config/themePresets';
import {framedSquaresStyle, squareGridIn} from '../ui/boardGeometry';
import {setLanguage} from '../../i18n';
import {setDevicePixelRatio} from '../../test/devicePixelRatio';
import {devicePxOf, installResizeObserver} from '../../test/resizeObserver';
import type {FakeRoom} from '../../test/resizeObserver';

/** The owner's screen: Windows at 125 %. */
const RATIO = 1.25;
/** Off a whole number by more than this, a length in device px is a fraction: the browser keeps 1/64 px, and the nudge
 * of ui/boardGeometry.ts (1/256 device px) stays under it. */
const WHOLE = 1 / 64;
const START = new Chess().fen();

/** A grid's squares and frame in device px, read from its inline style: the squares take the width, a frame is drawn
 * outside them (content-box), so no rounding of the border reaches the squares. */
function gridDevicePx(grid: HTMLElement) {
    const frame = grid.style.borderWidth === '' ? 0 : devicePxOf(grid.style.borderWidth, RATIO);
    if (frame > 0) expect(grid.style.boxSizing).toBe('content-box');
    const side = devicePxOf(grid.style.width, RATIO);
    return {side, frame, outer: side + 2 * frame};
}

/** The squares of `grid`, `count` a side, span whole device pixels, and so does its frame. */
function expectWholeSquares(grid: HTMLElement, count: number): number {
    const {frame, side} = gridDevicePx(grid);
    const square = side / count;
    expect(Math.abs(square - Math.round(square)) * count).toBeLessThan(WHOLE);
    expect(Math.abs(frame - Math.round(frame))).toBeLessThan(WHOLE);
    expect(devicePxOf(grid.style.height, RATIO)).toBeCloseTo(side, 6);
    return Math.round(square);
}

let room: FakeRoom | null = null;

beforeEach(() => {
    setLanguage('en');
    setDevicePixelRatio(RATIO);
});

afterEach(() => {
    room?.restore();
    room = null;
    setDevicePixelRatio(1);
});

describe('boards that take their width from the page lay out whole device pixels', () => {
    it("the lesson and puzzle board in the owner's 547.2 px column: squares of 85 device px, not 85.25", () => {
        room = installResizeObserver(547.2);
        render(<PuzzleBoard fen={START} orientation="white" interactive={false} onMove={vi.fn()}/>);
        const board = screen.getByTestId('puzzle-board');
        const grid = board.firstElementChild as HTMLElement;
        expect(expectWholeSquares(grid, 8)).toBe(85);
        expect(gridDevicePx(grid).frame).toBeCloseTo(1, 1);
        // The board box is the grid's size, frame included, so the arrows and the promotion dialog over it cover the board.
        expect(Math.abs(devicePxOf(board.style.width, RATIO) - gridDevicePx(grid).outer)).toBeLessThan(WHOLE);
        expect(Math.abs(devicePxOf(board.style.height, RATIO) - gridDevicePx(grid).outer)).toBeLessThan(WHOLE);
        expect(gridDevicePx(grid).outer).toBeLessThanOrEqual(547.2 * RATIO + WHOLE);
    });

    it('follows its room: a narrower column, a board of smaller whole squares', () => {
        room = installResizeObserver(547.2);
        render(<PuzzleBoard fen={START} orientation="white" interactive={false} onMove={vi.fn()}/>);
        act(() => room?.resize(400));
        const grid = screen.getByTestId('puzzle-board').firstElementChild as HTMLElement;
        // 400 px at 125 % is 500 device px; less the frame, 498 make squares of 62.
        expect(expectWholeSquares(grid, 8)).toBe(62);
    });

    it('until its room is measured (no ResizeObserver) the board fills its room as before', () => {
        render(<PuzzleBoard fen={START} orientation="white" interactive={false} onMove={vi.fn()}/>);
        const board = screen.getByTestId('puzzle-board');
        expect(board).toHaveClass('w-full', 'aspect-square');
        expect(board.style.width).toBe('');
        expect(board.firstElementChild).toHaveClass('w-full', 'h-full');
    });

    it('the coordinate trainer: eight equal ranks as well as eight equal files, 2 px frame', () => {
        room = installResizeObserver(420);
        render(<CoordBoard options={{side: 'white', coordinates: true, seconds: 30}}/>);
        const grid = screen.getByTestId('coord-board');
        expect(grid).toHaveClass('grid-cols-8', 'grid-rows-8');
        // 420 px at 125 % is 525 device px; less the two 2 px frames, 521 make squares of 65.
        expect(expectWholeSquares(grid, 8)).toBe(65);
        expect(gridDevicePx(grid).frame).toBeCloseTo(2, 1);
    });

    it('the placement puzzles: as many equal rows as columns on a board of any size', () => {
        room = installResizeObserver(300);
        render(<PlacementGame level={1} seed={1} onFinish={vi.fn()}/>);
        const grid = screen.getByTestId('puzzle-grid');
        const size = grid.style.gridTemplateColumns.match(/repeat\((\d+),/)?.[1];
        expect(size).toBeDefined();
        expect(grid.style.gridTemplateRows).toBe(grid.style.gridTemplateColumns);
        expectWholeSquares(grid, Number(size));
    });

    it('the preview of a theme set: whole squares, the frame wrapped around them', () => {
        room = installResizeObserver(180);
        render(<ThemePreview preset={findPreset('kids')!}/>);
        const frame = (screen.getByTestId('preview-kids').firstElementChild as HTMLElement).firstElementChild as HTMLElement;
        const grid = frame.lastElementChild as HTMLElement;
        // 180 px less the 6 px frame a side is 168 px, 210 device px: squares of 26.
        expect(expectWholeSquares(grid, 8)).toBe(26);
        expect(Number.parseFloat(frame.style.width)).toBeCloseTo(Number.parseFloat(grid.style.width) + 12, 6);
    });

    it('the auxiliary board of the coach panel', () => {
        room = installResizeObserver(260);
        render(<AuxBoard fen={START} flipped={false} lightColor="#eee" darkColor="#555"
                         renderPiece={() => null} onClose={vi.fn()}/>);
        const grid = screen.getByTestId('aux-board').querySelector('.grid-cols-8') as HTMLElement;
        // 260 px at 125 % is 325 device px; less the frame, 323 make squares of 40.
        expect(expectWholeSquares(grid, 8)).toBe(40);
        const box = (grid.parentElement as HTMLElement).style.width;
        expect(Math.abs(devicePxOf(box, RATIO) - gridDevicePx(grid).outer)).toBeLessThan(WHOLE);
    });
});

describe('a board never holds its column open', () => {
    it('every room takes its width from the page alone: its inline size is contained', () => {
        // A board of an explicit width would otherwise keep a flex item or a grid track from shrinking below it, so the
        // room, measured at the board's own width, would never let the board shrink when the window narrows.
        room = installResizeObserver(300);
        const rooms: HTMLElement[] = [];
        const {unmount} = render(<>
            <PuzzleBoard fen={START} orientation="white" interactive={false} onMove={vi.fn()}/>
            <CoordBoard options={{side: 'white', coordinates: false, seconds: 30}}/>
            <PlacementGame level={1} seed={1} onFinish={vi.fn()}/>
            <ThemePreview preset={findPreset('kids')!}/>
            <AuxBoard fen={START} flipped={false} lightColor="#eee" darkColor="#555" renderPiece={() => null} onClose={vi.fn()}/>
        </>);
        rooms.push(
            screen.getByTestId('puzzle-board').parentElement as HTMLElement,
            screen.getByTestId('coord-board').parentElement as HTMLElement,
            screen.getByTestId('puzzle-grid').parentElement as HTMLElement,
            screen.getByTestId('preview-kids').firstElementChild as HTMLElement,
            (screen.getByTestId('aux-board').querySelector('.grid-cols-8') as HTMLElement).parentElement!.parentElement as HTMLElement,
        );
        expect(rooms.map((element) => element.style.contain)).toEqual(Array(5).fill('inline-size'));
        unmount();
    });
});

describe('every board of the client is laid out by ui/boardGeometry.ts', () => {
    const components = resolve(__dirname, '..');
    /** A class list that makes an 8 by 8 grid on every screen (an unprefixed grid-cols-8): a board. */
    const BOARD_GRID = /(^|[\s"'`])grid-cols-8(?=[\s"'`])/;

    it('a component with an 8 by 8 grid imports the shared geometry, so no board is sized by its page alone', () => {
        const files = readdirSync(components, {recursive: true, encoding: 'utf8'})
            .filter((file) => file.endsWith('.tsx') && !file.includes('__tests__'));
        const boards = files.filter((file) => BOARD_GRID.test(readFileSync(join(components, file), 'utf8')));
        expect(boards.length).toBeGreaterThanOrEqual(7);
        // The main board's side comes from chessboard/hooks/useMainBoardSide.ts, which rounds it by the shared geometry
        // (task 48.40): the game board imports the hook, not the geometry itself.
        const sized = /from '(\.\.?\/)+((ui\/)?boardGeometry|(chessboard\/)?(hooks\/)?useMainBoardSide)'/;
        const unsized = boards
            .filter((file) => !sized.test(readFileSync(join(components, file), 'utf8')))
            .map((file) => relative(components, join(components, file)));
        expect(unsized).toEqual([]);
    });

    it('a framed board draws its frame outside its squares, never inside its width', () => {
        // Inside the width (border-box) a border the browser rounds takes the difference from the squares: Playwright's
        // emulated 125 % raised the lesson board's 0.8 px frame to 1 px, and every square lost 0.05 px (CI of train 188).
        const files = readdirSync(components, {recursive: true, encoding: 'utf8'})
            .filter((file) => file.endsWith('.tsx') && !file.includes('__tests__'));
        const inside = files.filter((file) => {
            const source = readFileSync(join(components, file), 'utf8');
            return /borderWidth\s*:/.test(source) && !/\bbox-content\b/.test(source);
        }).map((file) => relative(components, join(components, file)));
        expect(inside).toEqual([]);
        const grid = squareGridIn(547.2, RATIO, 1);
        expect(framedSquaresStyle(grid)).toEqual({boxSizing: 'content-box', width: grid.side, height: grid.side,
            borderWidth: grid.frame});
    });
});
