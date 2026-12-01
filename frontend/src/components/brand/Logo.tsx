// The regence logo (owner request 30.11.2026): an emblem and a wordmark, our own drawing.
// The name goes back to the Café de la Régence in Paris, where chess was played in the 18th and 19th centuries, so the
// emblem is a cameo medallion of that time - an ivory knight on dark wood in a gold rim under a small crown - drawn in
// clean flat shapes that stay sharp at 16 px; the wordmark is Playfair Display (a high-contrast serif in the spirit of
// 18th-century type, SIL OFL, bundled - ATTRIBUTION.md) with a soft gold sheen. The same emblem is the favicon and the app
// icon (frontend/public/favicon.svg, public/icons/icon.svg; the PNG icons are rendered from it).
// Used by the header (App.tsx).

import {useId} from 'react';

/** The gold of the rim, the crown and the plinth: light top, deep bottom. */
const GOLD = ['#FCE7A6', '#E9B949', '#B07A1E'] as const;
/** The dark wood of the medallion field. */
const FIELD = ['#5C3A21', '#241509'] as const;
/** The ivory of the knight. */
const IVORY = ['#FFF8EA', '#E6CFA4'] as const;
/** Outline of the knight, the crown and the plinth. */
const INK = '#1A0F07';

/**
 * Placement of the knight in the 48x48 emblem. The knight is drawn in its own coordinates; its plinth spans x 8..24.5 and
 * the knight's outline x 7.1..24.5. The group is shifted so the plinth (the visual axis of the figure) stands on the
 * medallion's vertical axis x = 24, like the crown above it (owner remark 01.12: the knight sat ~1.8 px right of centre).
 * The favicon and the app icon carry the same transform; a test keeps the copies equal.
 */
export const EMBLEM_AXIS_X = 24;
export const KNIGHT_SCALE = 1.02;
const PLINTH_CENTER_X = 8 + 16.5 / 2;
const KNIGHT_TOP_Y = 9.4;
export const KNIGHT_TRANSFORM =
    `translate(${(EMBLEM_AXIS_X - PLINTH_CENTER_X * KNIGHT_SCALE).toFixed(3)} ${KNIGHT_TOP_Y}) scale(${KNIGHT_SCALE})`;

/** The emblem alone: the medallion with the knight and the crown. Decoration: the link around it carries the name. */
export function LogoEmblem({size = 44}: { size?: number }) {
    // Gradient ids must be unique on the page (the emblem can appear twice); useId's characters are not all valid in url().
    const id = `logo${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`;
    return (
        <svg viewBox="0 0 48 48" width={size} height={size} aria-hidden className="shrink-0" data-testid="logo-emblem">
            <defs>
                <linearGradient id={`${id}g`} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0" stopColor={GOLD[0]}/><stop offset="0.5" stopColor={GOLD[1]}/><stop offset="1" stopColor={GOLD[2]}/>
                </linearGradient>
                <radialGradient id={`${id}f`} cx="0.4" cy="0.35" r="0.75">
                    <stop offset="0" stopColor={FIELD[0]}/><stop offset="1" stopColor={FIELD[1]}/>
                </radialGradient>
                <linearGradient id={`${id}i`} x1="0" y1="0" x2="1" y2="1">
                    <stop offset="0" stopColor={IVORY[0]}/><stop offset="1" stopColor={IVORY[1]}/>
                </linearGradient>
            </defs>
            <circle cx="24" cy="26" r="20" fill={`url(#${id}f)`} stroke={`url(#${id}g)`} strokeWidth="2.6"/>
            <circle cx="24" cy="26" r="16.6" fill="none" stroke={GOLD[1]} strokeOpacity="0.45" strokeWidth="0.8" strokeDasharray="1.2 1.6"/>
            <g transform={KNIGHT_TRANSFORM} stroke={INK} strokeLinejoin="round">
                <path fill={`url(#${id}i)`} strokeWidth="1.1"
                      d="M10 25C10 20 12.5 17.5 15 15.5L13 15.8C11.6 16 10.4 16.9 9.5 18L7.8 16.6C7.2 16.1 7.1 15.2 7.6 14.6L12 8.8C13 7.5 14 6.6 15 6L15.3 3.6L17.6 5.4C21.8 6.4 24.5 10 24.5 15.5C24.5 19 23.5 22 23 25Z"/>
                <path fill="#D9BE8C" stroke="none"
                      d="M19.5 7C22.5 8.8 23.8 12 23.8 15.5C23.8 19 23 22 22.6 24.3H20.6C21 21 21.6 18 21.3 14.5C21 11 20.4 8.8 19.5 7Z"/>
                <circle cx="14.6" cy="10" r="1" fill={INK} stroke="none"/>
                <rect x="8" y="25" width="16.5" height="2.6" rx="1.3" fill={`url(#${id}g)`} strokeWidth="0.9"/>
            </g>
            <path d="M15.8 8.6L14.6 2L19.4 5.4L24 0.6L28.6 5.4L33.4 2L32.2 8.6Z" fill={`url(#${id}g)`} stroke={INK}
                  strokeWidth="0.9" strokeLinejoin="round"/>
        </svg>
    );
}

/** The wordmark in the logo font with a gold sheen; `className` sets its visibility by width (the header decides). */
export function LogoWordmark({className = ''}: { className?: string }) {
    return (
        <span className={`font-logo font-bold tracking-[0.02em] leading-none bg-gradient-to-b from-[#FFF3D6] to-[#E9C27A] bg-clip-text text-transparent ${className}`}>
            regence
        </span>
    );
}
