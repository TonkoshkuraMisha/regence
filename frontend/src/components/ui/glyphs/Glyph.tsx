// A colour glyph of the regence set (artwork and style rules: glyphArt.tsx). Used by the header menu (nav/navGroups.ts),
// the puzzle modes (puzzles/puzzleModes.ts), the School cards (learn/LearnPage.tsx) and the /design showcase.
// A glyph next to a visible label is decoration (hidden from screen readers); a glyph shown alone gets a `title`, which
// the caller takes from the language catalog.

import {GLYPH_ART} from './glyphArt';
import type {GlyphName} from './glyphArt';
import {INK, OUTLINE} from './glyphArt';

interface Props {
    name: GlyphName;
    /** Width and height in CSS pixels. */
    size?: number;
    className?: string;
    /** Accessible name when the glyph stands without a visible label. */
    title?: string;
}

/** One glyph as inline SVG: crisp at any size and no extra network request. */
export function Glyph({name, size = 20, className, title}: Props) {
    return (
        <svg viewBox="0 0 32 32" width={size} height={size} className={`shrink-0 ${className ?? ''}`}
             role={title ? 'img' : undefined} aria-hidden={title ? undefined : true} aria-label={title}
             data-glyph={name} fill="none" stroke={INK} strokeWidth={OUTLINE} strokeLinejoin="round" strokeLinecap="round">
            {title && <title>{title}</title>}
            {GLYPH_ART[name]}
        </svg>
    );
}
