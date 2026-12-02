// The regence emblem (owner's choice of 01.12.2026 - wreath variant 2; redrawn 02.12.2026 after the owner found the
// enlarged logo raw): an ivory knight standing free inside a laurel wreath tied with a gold ribbon.
// Everything is computed, so the drawing stays exact at any size:
//   - the two branches are one generated branch and its mirror around the vertical axis x = 24;
//   - leaves are lanceolate (pointed tip, rounded base, widest a third of the way up), placed in pairs along a circular
//     stem at one fixed lean, shrinking evenly towards the tip, each overlapping the previous one the same way, with a
//     terminal leaf that continues the stem; three close laurel greens with a light vein;
//   - the knight is drawn on its own 100 x 100 grid (smooth curves, a shaded mane, eye, nostril and mouth) and stands on
//     a plinth that is part of the piece, centred on the axis;
//   - the ribbon is a knot and two notched tails, gold.
// Writes frontend/public/brand/emblem.svg (the header logo, components/brand/Logo.tsx) and the same picture as
// frontend/public/favicon.svg; the app icons are made from it by scripts/dev/build_pwa_icons.mjs.
// Run: node scripts/dev/build_emblem.mjs  (then node scripts/dev/build_pwa_icons.mjs)

import {mkdirSync, writeFileSync} from 'node:fs';
import {dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';
// Shared with the site (Node 24 runs these TypeScript files directly): the knight and the laurel geometry.
import * as K from '../../frontend/src/components/brand/knightShape.ts';
import {laurelLeaves, laurelStem, leafPath, veinPath} from '../../frontend/src/components/brand/laurel.ts';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const PUBLIC = join(ROOT, 'frontend', 'public');

/** The emblem is drawn on a 48 x 48 grid; the wreath is centred on (CX, CY). */
const CX = 24;
const CY = 24.4;
/** Radius of the stem the leaves grow from. */
const STEM_R = 18.6;
/**
 * The left branch runs from just left of the bottom (90 deg is straight down, angles grow clockwise, i.e. up the left
 * side) to the upper left, leaving a gap at the top between the two tips.
 */
const FROM_DEG = 104;
const TO_DEG = 246;
/** Leaf pairs along a branch (each pair: one leaf outside the stem, one inside), then the terminal leaf. */
const PAIRS = 11;
/** Leaf size at the base of the branch; towards the tip it shrinks to TIP_SCALE of it. */
const LEAF_LENGTH = 7.8;
const LEAF_WIDTH_RATIO = 0.42;
const TIP_SCALE = 0.62;
/** Inner leaves sit between the stem and the knight, so they are a little smaller. */
const INNER_SCALE = 0.84;
/** How far a leaf leans away from the stem, degrees. */
const LEAN_DEG = 32;

/** Three laurel greens [tip, middle, base]: close tones, so the wreath reads as one living branch. */
const LEAF_TONES = [
    ['#A9D67E', '#5FA548', '#2F6E33'],
    ['#9CCB73', '#549A42', '#2A652F'],
    ['#B3DC88', '#67AD4E', '#347538'],
];
const LEAF_OUTLINE = '#1C4222';
const VEIN = '#E4F4C8';
const STEM = '#3B6A2B';
const GOLD = ['#FFF0B8', '#EDC05A', '#B9862A'];
const IVORY = ['#FFFBF0', '#EAD7B0'];
const IVORY_SHADE = '#D4BC8E';
const INK = '#21140A';

const r = (n) => Number(n.toFixed(3));

/** The wreath of the emblem as a laurel spec (frontend/src/components/brand/laurel.ts). */
const LAUREL = {cx: CX, cy: CY, radius: STEM_R, fromDeg: FROM_DEG, toDeg: TO_DEG, pairs: PAIRS, leafLength: LEAF_LENGTH,
    widthRatio: LEAF_WIDTH_RATIO, tipScale: TIP_SCALE, innerScale: INNER_SCALE, leanDeg: LEAN_DEG, tones: 3};

function leafElement(leaf) {
    const vein = veinPath(leaf.length);
    return `<g transform="translate(${r(leaf.x)} ${r(leaf.y)}) rotate(${r(leaf.rotate)})">`
        + `<path d="${leafPath(leaf.length, leaf.width)}" fill="url(#leaf${leaf.tone})" stroke="${LEAF_OUTLINE}" stroke-width="0.32"/>`
        + `<path d="${vein}" stroke="${VEIN}" stroke-opacity="0.7" stroke-width="0.26" stroke-linecap="round" fill="none"/>`
        + '</g>';
}

/** Where the knight stands: its scale and top on the 48 grid; it is centred on the axis by its plinth. */
export const KNIGHT = {scale: 0.3, topY: 7.6};

function knight() {
    const tx = r(CX - K.KNIGHT_PLINTH_CENTRE_X * KNIGHT.scale);
    const eye = K.KNIGHT_EYE;
    return `<g transform="translate(${tx} ${KNIGHT.topY}) scale(${KNIGHT.scale})" stroke="${INK}" stroke-linejoin="round" stroke-linecap="round">
    <path d="${K.KNIGHT_PLINTH}" fill="url(#gold)" stroke-width="3"/>
    <path d="${K.KNIGHT_BODY}" fill="url(#ivory)" stroke-width="3.4"/>
    <path d="${K.KNIGHT_MANE_SHADE}" fill="url(#mane)" stroke="none"/>
    <path d="${K.KNIGHT_MANE_LIGHT}" fill="none" stroke="${IVORY[0]}" stroke-opacity="0.8" stroke-width="2"/>
    <path d="${K.KNIGHT_MOUTH}" fill="none" stroke-width="2.2"/>
    <path d="${K.KNIGHT_NOSTRIL}" fill="none" stroke-width="2.2"/>
    <ellipse cx="${eye.cx}" cy="${eye.cy}" rx="${eye.rx}" ry="${eye.ry}" transform="rotate(${eye.rotate} ${eye.cx} ${eye.cy})" fill="${INK}" stroke="none"/>
    <path d="${K.KNIGHT_PLINTH_LIGHT}" fill="none" stroke="${GOLD[0]}" stroke-opacity="0.9" stroke-width="1.6"/>
  </g>`;
}

/** The ribbon: a knot where the stems meet and two tails that fall outwards, each ending in a fishtail notch. */
function ribbon() {
    const y = 42;
    const tail = (d) => `M${r(CX + d * 0.9)} ${r(y - 0.2)}`
        + `Q${r(CX + d * 3.4)} ${r(y + 1)} ${r(CX + d * 6)} ${r(y + 3.3)}`
        + `L${r(CX + d * 5.1)} ${r(y + 4.1)}L${r(CX + d * 5.4)} ${r(y + 5.5)}`
        + `Q${r(CX + d * 2.8)} ${r(y + 3.2)} ${r(CX + d * 0.6)} ${r(y + 1.6)}Z`;
    return `<g stroke="${INK}" stroke-width="0.4" stroke-linejoin="round">
    <path d="${tail(-1)}" fill="url(#gold)"/>
    <path d="${tail(1)}" fill="url(#gold)"/>
    <rect x="${CX - 1.6}" y="${y - 1.4}" width="3.2" height="2.9" rx="1.1" fill="url(#gold)"/>
  </g>`;
}

export function emblemSvg() {
    const leaves = laurelLeaves(LAUREL).map(leafElement).join('\n    ');
    const gradients = LEAF_TONES.map(([tip, mid, base], i) =>
        `<linearGradient id="leaf${i}" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="${base}"/>`
        + `<stop offset="0.5" stop-color="${mid}"/><stop offset="1" stop-color="${tip}"/></linearGradient>`).join('\n    ');
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">
  <!-- The regence emblem: an ivory knight in a laurel wreath. Generated by scripts/dev/build_emblem.mjs - edit the script, not this file. Own work, CC0-1.0. -->
  <defs>
    ${gradients}
    <linearGradient id="gold" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${GOLD[0]}"/><stop offset="0.5" stop-color="${GOLD[1]}"/><stop offset="1" stop-color="${GOLD[2]}"/></linearGradient>
    <linearGradient id="mane" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="${IVORY_SHADE}" stop-opacity="0"/><stop offset="0.55" stop-color="${IVORY_SHADE}" stop-opacity="0.75"/><stop offset="1" stop-color="${IVORY_SHADE}"/></linearGradient>
    <linearGradient id="ivory" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${IVORY[0]}"/><stop offset="1" stop-color="${IVORY[1]}"/></linearGradient>
  </defs>
  <g id="branch">
    <path d="${laurelStem(LAUREL)}" fill="none" stroke="${STEM}" stroke-width="0.8" stroke-linecap="round"/>
    ${leaves}
  </g>
  <use href="#branch" transform="matrix(-1 0 0 1 ${2 * CX} 0)"/>
  ${knight()}
  ${ribbon()}
</svg>
`;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
    const svg = emblemSvg();
    mkdirSync(join(PUBLIC, 'brand'), {recursive: true});
    writeFileSync(join(PUBLIC, 'brand', 'emblem.svg'), svg);
    writeFileSync(join(PUBLIC, 'favicon.svg'), svg);
    console.log('brand/emblem.svg, favicon.svg');
}
