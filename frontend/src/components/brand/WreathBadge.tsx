// A small laurel wreath around a sign: the frame of the marks next to a player's name (owner's choice of 01.12.2026 among
// twelve wreaths - number 3, a gold wreath with the monogram R, for the sponsor badge; number 5, a green wreath with a
// cup, for today's tournament place). Our own drawing, in the same leaf style as the logo (scripts/dev/build_emblem.mjs):
// almond leaves along a circle, computed, so the two branches are exact mirror images; few and wide leaves, because the
// mark is drawn at 16-24 px. The sign inside is the caller's (children, on the same 24 x 24 canvas).
// Used by SponsorBadge.tsx and PodiumCup.tsx.

import type {ReactNode} from 'react';

/** The canvas side; the wreath is centred on (CENTRE, CENTRE). */
const CANVAS = 24;
const CENTRE = CANVAS / 2;
/** Radius of the branch line and the arc each branch covers (degrees, 90 = straight down, clockwise up the left side). */
const BRANCH_R = 9.4;
const FROM_DEG = 104;
const TO_DEG = 244;
/** Leaves per branch; their length and width at the base, shrinking towards the tip by TAPER. */
const LEAVES = 6;
const LEAF_LENGTH = 4.6;
const LEAF_WIDTH = 2.3;
const TAPER = 0.3;
/** How far a leaf leans out of the branch, degrees. */
const SPREAD_DEG = 30;
/** Outline of the leaves and of the signs. */
export const BADGE_INK = '#1A0F07';

/** Leaf colours of a wreath: three tones that alternate, light to deep. */
export type LeafTones = readonly [string, string, string];
export const GOLD_LEAVES: LeafTones = ['#F6D36B', '#E9B949', '#C8902A'];
export const GREEN_LEAVES: LeafTones = ['#7FD06A', '#4DB76A', '#2F8A4A'];

const r = (n: number) => Number(n.toFixed(2));

/** An almond leaf from its base (bx, by) pointing at `angle` (radians). */
function leaf(bx: number, by: number, angle: number, length: number, width: number): string {
    const tx = bx + length * Math.cos(angle);
    const ty = by + length * Math.sin(angle);
    const nx = (-Math.sin(angle) * width) / 2;
    const ny = (Math.cos(angle) * width) / 2;
    const mx = (bx + tx) / 2;
    const my = (by + ty) / 2;
    return `M${r(bx)} ${r(by)}Q${r(mx + nx * 2)} ${r(my + ny * 2)} ${r(tx)} ${r(ty)}Q${r(mx - nx * 2)} ${r(my - ny * 2)} ${r(bx)} ${r(by)}Z`;
}

/** The leaves of the left branch: [path, tone index]; the right branch is its mirror. */
function leftBranch(): [string, number][] {
    const out: [string, number][] = [];
    for (let i = 0; i < LEAVES; i += 1) {
        const t = i / (LEAVES - 1);
        const a = ((FROM_DEG + t * (TO_DEG - FROM_DEG)) * Math.PI) / 180;
        const bx = CENTRE + BRANCH_R * Math.cos(a);
        const by = CENTRE + BRANCH_R * Math.sin(a);
        const grow = a + Math.PI / 2;
        const scale = 1 - TAPER * t;
        const spread = (SPREAD_DEG * Math.PI) / 180;
        out.push([leaf(bx, by, grow - spread, LEAF_LENGTH * scale, LEAF_WIDTH * scale), i % 3]);
        if (i < LEAVES - 1) out.push([leaf(bx, by, grow + spread, LEAF_LENGTH * scale * 0.85, LEAF_WIDTH * scale * 0.85), (i + 1) % 3]);
    }
    return out;
}

/** Computed once: the shapes do not depend on props. */
const BRANCH = leftBranch();

interface Props {
    size: number;
    leaves: LeafTones;
    /** Colour of the bow at the bottom; none when absent. */
    ribbon?: string;
    /** The sign inside the wreath, drawn on the same 24 x 24 canvas. */
    children: ReactNode;
}

/** The wreath with a sign inside, as inline SVG (decoration: the caller names it). */
export function WreathBadge({size, leaves, ribbon, children}: Props) {
    const branch = BRANCH.map(([d, tone], i) => (
        <path key={i} d={d} fill={leaves[tone]} stroke={BADGE_INK} strokeWidth={0.45} strokeLinejoin="round"/>
    ));
    return (
        <svg viewBox={`0 0 ${CANVAS} ${CANVAS}`} width={size} height={size} aria-hidden className="shrink-0">
            <g>{branch}</g>
            <g transform={`translate(${CANVAS} 0) scale(-1 1)`}>{branch}</g>
            {ribbon && (
                <g fill={ribbon} stroke={BADGE_INK} strokeWidth={0.45} strokeLinejoin="round">
                    <path d="M12 20.6L9.4 23.2L8.8 22L10.9 20.2Z"/>
                    <path d="M12 20.6L14.6 23.2L15.2 22L13.1 20.2Z"/>
                    <circle cx={12} cy={20.6} r={1.2}/>
                </g>
            )}
            {children}
        </svg>
    );
}
