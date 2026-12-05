// A small laurel wreath around a sign: the frame of the marks next to a player's name (owner's choice of 01.12.2026 among
// twelve wreaths - number 3, a gold wreath with the monogram R, for the sponsor badge; number 5, a green wreath with a
// cup, for today's tournament place). Since 02.12.2026 the leaves are the shared laurel of the logo (brand/laurel.ts:
// lanceolate leaves in pairs, mirrored branches), each leaf shaded from a deep base to a light tip with a light vein,
// so the marks and the emblem are one family; fewer and wider leaves than the emblem, because the mark is drawn at
// 16-24 px. The sign inside is the caller's (children, on the same 24 x 24 canvas).
// Used by SponsorBadge.tsx and PodiumCup.tsx.

import {useId} from 'react';
import type {ReactNode} from 'react';
import {laurelLeaves, laurelStem, leafPath, veinPath} from './laurel';
import type {LaurelSpec} from './laurel';

/** The canvas side; the wreath is centred on (CENTRE, CENTRE). */
const CANVAS = 24;
const CENTRE = CANVAS / 2;
/** The wreath of a mark: the shared laurel (laurel.ts) sized for 16-24 px. */
const BADGE_LAUREL: LaurelSpec = {cx: CENTRE, cy: CENTRE + 0.2, radius: 9.2, fromDeg: 106, toDeg: 242, pairs: 5,
    leafLength: 4.9, widthRatio: 0.46, tipScale: 0.66, innerScale: 0.84, leanDeg: 32, tones: 1};
/** Outline of the leaves and of the signs. */
export const BADGE_INK = '#1A0F07';

/** Leaf colours of a wreath: tip (light), middle, base (deep) - a leaf is shaded along its length. */
export type LeafTones = readonly [string, string, string];
export const GOLD_LEAVES: LeafTones = ['#FFE9A0', '#EDC05A', '#B9862A'];
export const GREEN_LEAVES: LeafTones = ['#A9D67E', '#5FA548', '#2F6E33'];

/** Computed once: the shapes do not depend on props. */
const LEAVES = laurelLeaves(BADGE_LAUREL);
const STEM = laurelStem(BADGE_LAUREL);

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
    // The leaf gradient id must be unique on the page (a list shows many marks); useId's characters are not all valid in url().
    const id = `leaf${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`;
    const branch = (
        <g>
            <path d={STEM} fill="none" stroke={leaves[2]} strokeWidth={0.6} strokeLinecap="round"/>
            {LEAVES.map((leaf, i) => (
                <g key={i} transform={`translate(${leaf.x} ${leaf.y}) rotate(${leaf.rotate})`}>
                    <path d={leafPath(leaf.length, leaf.width)} fill={`url(#${id})`} stroke={BADGE_INK} strokeWidth={0.36}
                          strokeLinejoin="round"/>
                    <path d={veinPath(leaf.length)} stroke="#FFFFFF" strokeOpacity={0.45} strokeWidth={0.22} strokeLinecap="round"/>
                </g>
            ))}
        </g>
    );
    return (
        <svg viewBox={`0 0 ${CANVAS} ${CANVAS}`} width={size} height={size} aria-hidden className="shrink-0">
            <defs>
                <linearGradient id={id} x1="0" y1="1" x2="0" y2="0">
                    <stop offset="0" stopColor={leaves[2]}/>
                    <stop offset="0.5" stopColor={leaves[1]}/>
                    <stop offset="1" stopColor={leaves[0]}/>
                </linearGradient>
            </defs>
            {branch}
            <g transform={`translate(${CANVAS} 0) scale(-1 1)`}>{branch}</g>
            {ribbon && (
                <g fill={ribbon} stroke={BADGE_INK} strokeWidth={0.4} strokeLinejoin="round">
                    <path d="M11.4 20.6Q9.6 21.4 8 23.2L8.8 23.6L8.6 22.6Q10.2 21.9 11.6 21.6Z"/>
                    <path d="M12.6 20.6Q14.4 21.4 16 23.2L15.2 23.6L15.4 22.6Q13.8 21.9 12.4 21.6Z"/>
                    <rect x={11} y={19.9} width={2} height={1.9} rx={0.7}/>
                </g>
            )}
            {children}
        </svg>
    );
}
