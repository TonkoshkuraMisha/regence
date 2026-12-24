// --- FILE: frontend/src/components/ui/diagramGeometry.ts ---
// The geometry of a position diagram (ui/MiniDiagram.tsx) on the screen it is drawn on: every square spans the same whole
// number of device pixels, and so does the frame. A square of a fractional size has its edges at other fractions of a
// device pixel, and the browser paints some squares a pixel or two wider or taller than their neighbours. The owner saw
// it at Windows' 125 % on 24.12.2026: the 112 px diagram of a position card has squares of 13.75 CSS px, 17.19 device
// pixels, and Chromium painted them 15.7 to 17.9 pixels. The ratio of device to CSS pixels comes from
// hooks/useDevicePixelRatio.ts.

/** The frame's width in CSS px before it is rounded to device pixels: as wide as the browser draws a 1 px border. */
const FRAME_CSS_PX = 1;
/** Floating-point slack: a product meant to be whole may come out a hair short (112 * 1.1 / 8 is 15.400000000000002). */
const EPSILON = 1e-9;

export interface DiagramGeometry {
    /** The side of the eight squares together, CSS px; the frame is drawn outside it. */
    side: number;
    /** The frame's width, CSS px. */
    frame: number;
}

/**
 * The geometry of a diagram of `size` CSS px on a screen of `ratio` device pixels per CSS px. A square takes the largest
 * whole number of device pixels (at least one) that keeps the eight squares within `size`; the frame takes the whole
 * number of device pixels a 1 px border takes (at least one).
 */
export function diagramGeometry(size: number, ratio: number): DiagramGeometry {
    const square = Math.max(1, Math.floor((size * ratio) / 8 + EPSILON));
    const frame = Math.max(1, Math.floor(FRAME_CSS_PX * ratio + EPSILON));
    return {side: (8 * square) / ratio, frame: frame / ratio};
}
