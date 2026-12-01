// The regence emblem (owner request 01.12.2026; variant 2 of the owner's choice of twelve wreaths, 01.12): an ivory knight
// standing free inside a large laurel wreath - no medallion behind it - two branches of bright, individually shaded
// leaves that almost close into a circle, tied at the bottom with a gold ribbon. The leaves are
// computed, not hand-placed, so the two branches are exact mirror images around the vertical axis x = 24.
// Writes frontend/public/brand/emblem.svg (the header logo, components/brand/Logo.tsx) and the same picture as
// frontend/public/favicon.svg; the app icons are made from it by scripts/dev/build_pwa_icons.mjs.
// Run: node scripts/dev/build_emblem.mjs  (then node scripts/dev/build_pwa_icons.mjs)

import {mkdirSync, writeFileSync} from 'node:fs';
import {dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const PUBLIC = join(ROOT, 'frontend', 'public');

/** The emblem is drawn on a 48x48 grid; the wreath is centred on (CX, CY). */
const CX = 24;
const CY = 24;
/** Radius of the branch line the leaves grow from. */
const BRANCH_R = 19.3;
/** Each branch runs from the bottom (90 deg, y down) up the side and stops short of the top, leaving a small gap. */
const BRANCH_FROM_DEG = 100;
const BRANCH_TO_DEG = 246;
/** Leaf pairs per branch (one leaf outside the branch line, one inside), and the tip leaf. */
const PAIRS = 10;
/** Leaf length and width at the base of the branch; they shrink towards the tip. */
const LEAF_LENGTH = 8.4;
const LEAF_WIDTH = 4.0;
const TIP_SCALE = 0.6;
/** Inner leaves are a little smaller: they sit between the stem and the medallion. */
const INNER_SCALE = 0.8;
/** How far a leaf leans away from the branch, degrees. */
const LEAF_SPREAD_DEG = 30;

/** Leaf colours: [light edge, body, deep base] - three greens so the wreath shimmers instead of being one flat colour. */
const LEAF_SHADES = [
    ['#F2FFB0', '#9BDB3E', '#3C8E1E'],
    ['#DDFBA0', '#64C74B', '#1E7330'],
    ['#C9F58C', '#38B055', '#13602F'],
];
const LEAF_OUTLINE = '#0F3A1A';
const VEIN = '#F3FFD6';
const STEM = '#4A6B1F';
const GOLD = ['#FCE7A6', '#E9B949', '#B07A1E'];
const IVORY = ['#FFF8EA', '#E6CFA4'];
const INK = '#1A0F07';

const round = (n) => Number(n.toFixed(3));

/** A pointed leaf of the given length and width, pointing up (-y) from its centre. */
function leafPath(length, width) {
    const h = length / 2;
    const w = width / 2;
    return `M0 ${round(-h)}C${round(w * 1.3)} ${round(-h * 0.5)} ${round(w * 1.25)} ${round(h * 0.6)} 0 ${round(h)}`
        + `C${round(-w * 1.25)} ${round(h * 0.6)} ${round(-w * 1.3)} ${round(-h * 0.5)} 0 ${round(-h)}Z`;
}

/** Leaves of the right branch (the left one is its mirror): position, rotation, size, shade. */
function rightBranchLeaves() {
    const leaves = [];
    for (let i = 0; i <= PAIRS; i++) {
        const t = i / PAIRS;
        // The right branch: from the bottom counter-clockwise up the right side (angles decrease from 90 to -64).
        const phi = ((180 - (BRANCH_FROM_DEG + (BRANCH_TO_DEG - BRANCH_FROM_DEG) * t)) * Math.PI) / 180;
        const bx = CX + BRANCH_R * Math.cos(phi);
        const by = CY + BRANCH_R * Math.sin(phi);
        // Direction of growth along the branch (towards the tip), in degrees for SVG rotate (0 = pointing up).
        const tangent = (Math.atan2(-Math.cos(phi), Math.sin(phi)) * 180) / Math.PI;
        const scale = 1 - (1 - TIP_SCALE) * t;
        const length = LEAF_LENGTH * scale;
        const width = LEAF_WIDTH * scale;
        if (i === PAIRS) {
            leaves.push({x: bx, y: by, rotate: tangent, length: length * 1.05, width, shade: 0});
            break;
        }
        // Outer and inner leaf, each set back along the branch so its base touches the stem.
        for (const side of [1, -1]) {
            const angle = tangent + side * LEAF_SPREAD_DEG;
            const rad = (angle * Math.PI) / 180;
            const sideScale = side > 0 ? 1 : INNER_SCALE;
            const ox = Math.sin(rad) * length * sideScale * 0.44;
            const oy = -Math.cos(rad) * length * sideScale * 0.44;
            leaves.push({
                x: bx + ox, y: by + oy, rotate: angle, length: length * sideScale, width: width * sideScale,
                shade: (i + (side > 0 ? 0 : 1)) % LEAF_SHADES.length,
            });
        }
    }
    return leaves;
}

/** The stem of the right branch as an arc. */
function rightStem() {
    const a = ((180 - BRANCH_FROM_DEG) * Math.PI) / 180;
    const b = ((180 - BRANCH_TO_DEG) * Math.PI) / 180;
    const p = (phi) => `${round(CX + BRANCH_R * Math.cos(phi))} ${round(CY + BRANCH_R * Math.sin(phi))}`;
    return `M${p(a)}A${BRANCH_R} ${BRANCH_R} 0 0 0 ${p(b)}`;
}

function leafElement(leaf) {
    const d = leafPath(leaf.length, leaf.width);
    const vein = `M0 ${round(leaf.length * 0.38)}L0 ${round(-leaf.length * 0.36)}`;
    return `<g transform="translate(${round(leaf.x)} ${round(leaf.y)}) rotate(${round(leaf.rotate)})">`
        + `<path d="${d}" fill="url(#leaf${leaf.shade})" stroke="${LEAF_OUTLINE}" stroke-width="0.36"/>`
        + `<path d="${vein}" stroke="${VEIN}" stroke-opacity="0.75" stroke-width="0.3" stroke-linecap="round" fill="none"/>`
        + '</g>';
}

/**
 * The knight (the same drawing as the previous cameo), centred on the axis inside the wreath. Scale 0.84 (was 0.7 on a
 * medallion): the owner asked for a slightly larger knight once the medallion was gone; topY centres its 24-unit height a
 * little above the wreath centre, clear of the ribbon.
 */
const KNIGHT = {scale: 0.84, plinthCentreX: 16.25, topY: 10.6};
function knight() {
    const tx = round(CX - KNIGHT.plinthCentreX * KNIGHT.scale);
    return `<g transform="translate(${tx} ${KNIGHT.topY}) scale(${KNIGHT.scale})" stroke="${INK}" stroke-linejoin="round">
    <path fill="url(#ivory)" stroke-width="1.2" d="M10 25C10 20 12.5 17.5 15 15.5L13 15.8C11.6 16 10.4 16.9 9.5 18L7.8 16.6C7.2 16.1 7.1 15.2 7.6 14.6L12 8.8C13 7.5 14 6.6 15 6L15.3 3.6L17.6 5.4C21.8 6.4 24.5 10 24.5 15.5C24.5 19 23.5 22 23 25Z"/>
    <path fill="#D9BE8C" stroke="none" d="M19.5 7C22.5 8.8 23.8 12 23.8 15.5C23.8 19 23 22 22.6 24.3H20.6C21 21 21.6 18 21.3 14.5C21 11 20.4 8.8 19.5 7Z"/>
    <circle cx="14.6" cy="10" r="1.05" fill="${INK}" stroke="none"/>
    <rect x="8" y="25" width="16.5" height="2.6" rx="1.3" fill="url(#gold)" stroke-width="1"/>
  </g>`;
}

/** The ribbon that ties the two stems at the bottom: a bow and two tails, gold. */
function ribbon() {
    return `<g stroke="${INK}" stroke-width="0.45" stroke-linejoin="round">
    <path d="M${CX} 42.2L${CX - 4.4} 46.6L${CX - 2.6} 46.9L${CX - 1.2} 45.4Z" fill="url(#gold)"/>
    <path d="M${CX} 42.2L${CX + 4.4} 46.6L${CX + 2.6} 46.9L${CX + 1.2} 45.4Z" fill="url(#gold)"/>
    <path d="M${CX} 42.4C${CX - 2.4} 40.2 ${CX - 4.6} 40.4 ${CX - 4.4} 42.4C${CX - 4.2} 44.2 ${CX - 2} 43.8 ${CX} 42.4Z" fill="url(#gold)"/>
    <path d="M${CX} 42.4C${CX + 2.4} 40.2 ${CX + 4.6} 40.4 ${CX + 4.4} 42.4C${CX + 4.2} 44.2 ${CX + 2} 43.8 ${CX} 42.4Z" fill="url(#gold)"/>
    <circle cx="${CX}" cy="42.4" r="1.15" fill="url(#gold)"/>
  </g>`;
}

export function emblemSvg() {
    const right = rightBranchLeaves();
    const leaves = right.map(leafElement).join('\n    ');
    const gradients = LEAF_SHADES.map(([edge, body, base], i) =>
        `<linearGradient id="leaf${i}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${edge}"/>`
        + `<stop offset="0.45" stop-color="${body}"/><stop offset="1" stop-color="${base}"/></linearGradient>`).join('\n    ');
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">
  <!-- The regence emblem: an ivory knight in a laurel wreath. Generated by scripts/dev/build_emblem.mjs - edit the script, not this file. Own work, CC0-1.0. -->
  <defs>
    ${gradients}
    <linearGradient id="gold" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${GOLD[0]}"/><stop offset="0.5" stop-color="${GOLD[1]}"/><stop offset="1" stop-color="${GOLD[2]}"/></linearGradient>
    <linearGradient id="ivory" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${IVORY[0]}"/><stop offset="1" stop-color="${IVORY[1]}"/></linearGradient>
  </defs>
  <g id="branch">
    <path d="${rightStem()}" fill="none" stroke="${STEM}" stroke-width="0.9" stroke-linecap="round"/>
    ${leaves}
  </g>
  <use href="#branch" transform="matrix(-1 0 0 1 ${2 * CX} 0)"/>
  ${knight()}
  ${ribbon()}
</svg>
`;
}

const svg = emblemSvg();
mkdirSync(join(PUBLIC, 'brand'), {recursive: true});
writeFileSync(join(PUBLIC, 'brand', 'emblem.svg'), svg);
writeFileSync(join(PUBLIC, 'favicon.svg'), svg);
console.log('brand/emblem.svg, favicon.svg');
