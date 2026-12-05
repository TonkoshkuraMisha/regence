// --- FILE: frontend/src/components/brand/knightShape.ts ---
// The regence knight (02.12.2026): one drawing for the logo emblem (scripts/dev/build_emblem.mjs) and the "Play" glyph
// (ui/glyphs/glyphArt.tsx), so the two always match. Drawn on its own 100 x 100 grid, facing left: chest, throat, jaw,
// muzzle, forehead and ear, then the mane down the back; the plinth is part of the piece. Plain path strings, no React,
// so the Node build script imports this file too.

/** The head and neck. */
export const KNIGHT_BODY = 'M31 85C30 73 35 64 45 57C38 58 30 61 23 60C17 59 12.5 55 13.5 50C14.5 45 19.5 41 25.5 36'
    + 'C31.5 31 36 26 40 21L42.5 9.5L51 17.5C65 20.5 75.5 33.5 76.5 51.5C77.5 65.5 73 77 71 85Z';
/** The shaded side of the mane (drawn over the body, no outline). */
export const KNIGHT_MANE_SHADE = 'M51 17.5C65 20.5 75.5 33.5 76.5 51.5C77.5 65.5 73 77 71 85H57C63 72 65 55 59 39'
    + 'C56 31 53.5 24 51 17.5Z';
/** The light line along the mane. */
export const KNIGHT_MANE_LIGHT = 'M55 24C63 29 69 39 70.5 50';
/** Mouth and nostril lines. */
export const KNIGHT_MOUTH = 'M14 55.5L22.5 56.5';
export const KNIGHT_NOSTRIL = 'M18.5 49.5Q21.5 48.2 23 51';
/** The eye: an ellipse turned along the head. */
export const KNIGHT_EYE = {cx: 35.5, cy: 32, rx: 2.9, ry: 2.2, rotate: -25};
/** The plinth the knight stands on, and its light top edge. */
export const KNIGHT_PLINTH = 'M20 85H80A3 3 0 0 1 83 88V92A3 3 0 0 1 80 95H20A3 3 0 0 1 17 92V88A3 3 0 0 1 20 85Z';
export const KNIGHT_PLINTH_LIGHT = 'M24 88.5H76';
/** The centre of the plinth: where an axis of symmetry must pass. */
export const KNIGHT_PLINTH_CENTRE_X = 50;
/** The vertical extent of the drawing on its grid (ear tip to plinth bottom). */
export const KNIGHT_TOP_Y = 9.5;
export const KNIGHT_BOTTOM_Y = 95;
