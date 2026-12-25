// The boards' geometry (ui/boardGeometry.ts): at every common screen scale each square and the frame span whole device
// pixels, a board stays within its room, and the rounding takes less than one device pixel a square. Chrome's layout cut
// is modelled as it works: the CSS length is a 32-bit float, multiplied by the zoom (another float) and cut to 1/64 px.

import {describe, expect, it} from 'vitest';
import {cssPxOfDevicePx, diagramGeometry, frameDevicePx, squareGridIn} from '../boardGeometry';

/** Zoomed out, plain, zoomed in, Windows' 110/125/137.5/150/175 %, Retina, phones and Windows at 125 % zoomed 110 %. */
const RATIOS = [0.67, 0.8, 0.9, 1, 1.1, 1.125, 1.25, 1.375, 1.5, 1.75, 2, 2.25, 2.5, 2.625, 2.75, 3];
/** Off a whole number by more than this, a size in device pixels is a fraction. */
const WHOLE = 1e-6;
/** The nudge of ui/boardGeometry.ts, device px: under 1/64 px, so the browser's cut never sees it. */
const UNDER_LAYOUT_UNIT = 1 / 64;

/** The device px Chrome lays out for a CSS length: float32 times the float32 zoom, cut down to 1/64 px. */
const chromeLayoutDevicePx = (css: number, ratio: number) =>
    Math.trunc(Math.fround(Math.fround(css) * Math.fround(ratio)) * 64) / 64;

/** A length in CSS px is whole device pixels: it lays out as exactly `devicePx` and holds at most the nudge more. */
function expectWholeDevicePx(css: number, ratio: number, devicePx: number) {
    expect(chromeLayoutDevicePx(css, ratio)).toBe(devicePx);
    expect(css * ratio).toBeGreaterThan(devicePx - WHOLE);
    expect(css * ratio).toBeLessThan(devicePx + UNDER_LAYOUT_UNIT);
}

describe('cssPxOfDevicePx', () => {
    it('writes a length CSS px hold exactly as it is', () => {
        expect(cssPxOfDevicePx(136, 1)).toBe(136);
        expect(cssPxOfDevicePx(168, 1.5)).toBe(112);
        expect(cssPxOfDevicePx(129, 2)).toBe(64.5);
        expect(cssPxOfDevicePx(0, 1.25)).toBe(0);
    });

    it('nudges a length CSS px cannot hold, so the cut keeps every device pixel', () => {
        // 104 device px at 1.375 is 75.6363... CSS px: unnudged, Chrome's arithmetic comes back with 103.984.
        expect(chromeLayoutDevicePx(104 / 1.375, 1.375)).toBe(103.984375);
        expect(chromeLayoutDevicePx(cssPxOfDevicePx(104, 1.375), 1.375)).toBe(104);
        for (const ratio of RATIOS) {
            for (let devicePx = 1; devicePx <= 2400; devicePx += 1) {
                expectWholeDevicePx(cssPxOfDevicePx(devicePx, ratio), ratio, devicePx);
            }
        }
    });
});

describe('frameDevicePx', () => {
    it('rounds a frame down to whole device pixels as a border is drawn, never below one, and none for none', () => {
        expect(frameDevicePx(1, 1.25)).toBe(1);
        expect(frameDevicePx(2, 1.25)).toBe(2);
        expect(frameDevicePx(1, 2)).toBe(2);
        expect(frameDevicePx(1, 0.8)).toBe(1);
        expect(frameDevicePx(2, 1.1)).toBe(2);
        expect(frameDevicePx(0, 1.5)).toBe(0);
    });
});

describe('squareGridIn', () => {
    it('gives the lesson board of a 100 % screen equal squares: 518 px made 64.75 px squares, painted 64 and 65', () => {
        expect(squareGridIn(518, 1, 1)).toEqual({side: 512, frame: 1, outer: 514, squareDevicePx: 64});
    });

    it("rounds the owner's 125 % board down to whole pixels: 547.2 CSS px made squares of 85.25 device px", () => {
        const grid = squareGridIn(547.2, 1.25, 1);
        expect(grid.squareDevicePx).toBe(85);
        expectWholeDevicePx(grid.side, 1.25, 680);
        expectWholeDevicePx(grid.frame, 1.25, 1);
    });

    it('a board without a frame fills its box: the game board', () => {
        const grid = squareGridIn(560, 1.25);
        expect(grid.frame).toBe(0);
        expect(grid.outer).toBe(grid.side);
        expect(grid.squareDevicePx).toBe(87);
    });

    it('lays out a board of any number of squares a side: the trainers of 4 to 8 squares', () => {
        const grid = squareGridIn(300, 1.25, 2, 5);
        expect(grid.squareDevicePx).toBe(74);
        expectWholeDevicePx(grid.side, 1.25, 370);
        expectWholeDevicePx(grid.frame, 1.25, 2);
    });

    it('at every common scale and room the squares and the frame are whole device pixels and the board fits its room', () => {
        for (const ratio of RATIOS) {
            for (const frameCss of [0, 1, 2]) {
                for (let room = 120; room <= 1400; room += 3.3) {
                    const grid = squareGridIn(room, ratio, frameCss);
                    const frame = frameDevicePx(frameCss, ratio);
                    expectWholeDevicePx(grid.side, ratio, grid.squareDevicePx * 8);
                    if (frameCss > 0) expectWholeDevicePx(grid.frame, ratio, frame);
                    expect(grid.outer).toBeCloseTo(grid.side + 2 * grid.frame, 9);
                    // Within the room, and less than one device pixel a square below it.
                    expect(grid.outer * ratio).toBeLessThan(room * ratio + 3 * UNDER_LAYOUT_UNIT);
                    expect((room - grid.outer) * ratio).toBeLessThan(8 + WHOLE);
                }
            }
        }
    });

    it('a room too small for eight device pixels still gets one pixel a square', () => {
        expect(squareGridIn(3, 1, 1).squareDevicePx).toBe(1);
    });
});

describe('diagramGeometry', () => {
    it("draws the 112 px diagram of a position card on whole device pixels at the owner's 125 %", () => {
        // 112 * 1.25 = 140 device px would make squares of 17.5; squares of 17 make 136 device px.
        const {side, frame} = diagramGeometry(112, 1.25);
        expectWholeDevicePx(side, 1.25, 136);
        expectWholeDevicePx(frame, 1.25, 1);
    });

    it('keeps the size where it already falls on whole device pixels, and a 1 px frame as the browser draws a border', () => {
        expect(diagramGeometry(112, 1)).toEqual({side: 112, frame: 1});
        expect(diagramGeometry(112, 2)).toEqual({side: 112, frame: 1});
        expect(diagramGeometry(160, 1.25).side).toBe(160);
        expect(diagramGeometry(112, 1.5).side).toBe(112);
        expectWholeDevicePx(diagramGeometry(112, 1.5).frame, 1.5, 1);
    });

    it('at every common scale a square and the frame are whole device pixels, and the squares stay within the size', () => {
        for (const ratio of RATIOS) {
            for (let size = 48; size <= 240; size += 1) {
                const {side, frame} = diagramGeometry(size, ratio);
                const square = Math.floor((size * ratio) / 8 + 1e-9);
                expectWholeDevicePx(side, ratio, square * 8);
                expectWholeDevicePx(frame, ratio, frameDevicePx(1, ratio));
                expect(side * ratio).toBeLessThan(size * ratio + UNDER_LAYOUT_UNIT);
                expect(size - side).toBeLessThan(8 / ratio);
            }
        }
    });

    it('a diagram too small for eight device pixels still gets one pixel a square', () => {
        expect(diagramGeometry(2, 1)).toEqual({side: 8, frame: 1});
    });
});
