// The diagram's geometry (ui/diagramGeometry.ts): at every common screen scale each square and the frame span whole device
// pixels, the squares stay within the size asked for, and the rounding takes less than one square's pixel per square.

import {describe, expect, it} from 'vitest';
import {diagramGeometry} from '../diagramGeometry';

/** Zoomed out, plain, zoomed in, Windows' 125/150/175 %, Retina and phones. */
const RATIOS = [0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3];
/** Off a whole number by more than this, a size in device pixels is a fraction. */
const WHOLE = 1e-6;

const offWhole = (value: number) => Math.abs(value - Math.round(value));

describe('diagramGeometry', () => {
    it("draws the 112 px diagram of a position card on whole device pixels at the owner's 125 %", () => {
        // 112 * 1.25 = 140 device px would make squares of 17.5; squares of 17 make 136 device px, 108.8 CSS px.
        expect(diagramGeometry(112, 1.25)).toEqual({side: 108.8, frame: 0.8});
    });

    it('keeps the size where it already falls on whole device pixels, and a 1 px frame as the browser draws a border', () => {
        expect(diagramGeometry(112, 1)).toEqual({side: 112, frame: 1});
        expect(diagramGeometry(112, 1.5)).toEqual({side: 112, frame: 1 / 1.5});
        expect(diagramGeometry(112, 2)).toEqual({side: 112, frame: 1});
        expect(diagramGeometry(160, 1.25)).toEqual({side: 160, frame: 0.8});
    });

    it('at every common scale a square and the frame are whole device pixels, and the squares stay within the size', () => {
        for (const ratio of RATIOS) {
            for (let size = 48; size <= 240; size += 1) {
                const {side, frame} = diagramGeometry(size, ratio);
                expect(offWhole((side * ratio) / 8)).toBeLessThan(WHOLE);
                expect(offWhole(frame * ratio)).toBeLessThan(WHOLE);
                expect(frame * ratio).toBeGreaterThan(1 - WHOLE);
                expect(side).toBeLessThan(size + WHOLE);
                expect(size - side).toBeLessThan(8 / ratio);
            }
        }
    });

    it('a diagram too small for eight device pixels still gets one pixel a square', () => {
        expect(diagramGeometry(2, 1)).toEqual({side: 8, frame: 1});
    });
});
