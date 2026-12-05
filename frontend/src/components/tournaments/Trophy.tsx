// --- FILE: frontend/src/components/tournaments/Trophy.tsx ---
// The trophy of places 1-3 (SVG drawn by code, no third-party image): the large one of the prize winner's celebration
// (TournamentCelebration.tsx) and the small ones of the finished arena's podium (arena/ArenaPodium.tsx). The palettes
// MEDALS are shared with the celebration's rays and heading.

import {useId} from 'react';

/** Place medal palette: metal shades, background glow, ray colour and the heading key in the celebration.* catalogue. */
export interface Medal {
    light: string;
    main: string;
    dark: string;
    glow: string;
    ray: string;
    key: 'first' | 'second' | 'third';
}

/** Palettes for places 1-3. */
export const MEDALS: Record<1 | 2 | 3, Medal> = {
    1: {light: '#fff4b8', main: '#e2b33c', dark: '#8a6510', glow: 'rgba(255, 210, 90, 0.55)', ray: 'rgba(255, 215, 110, 0.16)', key: 'first'},
    2: {light: '#ffffff', main: '#c3c7cf', dark: '#6d717a', glow: 'rgba(220, 228, 240, 0.5)', ray: 'rgba(225, 232, 245, 0.14)', key: 'second'},
    3: {light: '#ffd9b0', main: '#c27a3e', dark: '#6b3a16', glow: 'rgba(230, 150, 90, 0.5)', ray: 'rgba(235, 160, 100, 0.15)', key: 'third'},
};

// Laurel wreath geometry in the trophy SVG coordinates: centre, arc radius, branch start and end angles (degrees), number of leaf pairs.
const WREATH = {cx: 160, cy: 165, r: 132, from: 100, to: 235, leaves: 12};

/**
 * Left laurel branch: leaves in pairs along a circle arc around the trophy - from the bottom (at the base) up to the cup rim;
 * a leaf pair is directed along the tangent. Each pair "grows" with a delay. The right branch mirrors the left.
 */
/** One branch of the wreath; gradient - the id of the laurel gradient of this trophy (ids are unique per trophy). */
function LaurelBranch({gradient}: { gradient: string }) {
    const {cx, cy, r, from, to, leaves} = WREATH;
    const point = (deg: number) => [cx + r * Math.cos((deg * Math.PI) / 180), cy + r * Math.sin((deg * Math.PI) / 180)];
    const [x0, y0] = point(from);
    const [x1, y1] = point(to);
    const pairs = Array.from({length: leaves}, (_, i) => {
        const deg = from + ((to - from) * i) / (leaves - 1);
        const [x, y] = point(deg);
        return {x, y, tangent: deg + 90, scale: 1 - i * 0.03, delay: 0.5 + i * 0.07};
    });
    return (
        <g>
            <path d={`M ${x0} ${y0} A ${r} ${r} 0 0 1 ${x1} ${y1}`} fill="none" stroke="#4d7a2c" strokeWidth="3" strokeLinecap="round"/>
            {pairs.map((leaf, i) => (
                <g key={i} transform={`translate(${leaf.x} ${leaf.y}) rotate(${leaf.tangent}) scale(${leaf.scale})`}>
                    <g className="regence-leaf" style={{animationDelay: `${leaf.delay}s`}}>
                        <ellipse cx={-4} cy={-9} rx={15} ry={6} fill={`url(#${gradient})`} transform="rotate(-28)"/>
                        <ellipse cx={-4} cy={9} rx={15} ry={6} fill={`url(#${gradient})`} transform="rotate(28)"/>
                    </g>
                </g>
            ))}
        </g>
    );
}

/** Trophy in the place colour (SVG) with a laurel wreath and a glint; the left wreath branch is mirrored into the right one. */
export function Trophy({place, className = 'w-[min(78vw,360px)] h-auto drop-shadow-[0_10px_30px_rgba(0,0,0,0.5)]', testId}: {
    place: 1 | 2 | 3;
    /** Size and shadow; the celebration's large trophy by default. */
    className?: string;
    testId?: string;
}) {
    const m = MEDALS[place];
    // Ids unique per trophy: several on one page (the arena podium) must not share one gradient.
    const uid = useId().replace(/:/g, '');
    return (
        <svg viewBox="0 0 320 340" className={className}
             role="img" aria-hidden="true" data-testid={testId ?? `celebration-trophy-${place}`}>
            <defs>
                <linearGradient id={`${uid}-cup`} x1="0" x2="1" y1="0" y2="0">
                    <stop offset="0" stopColor={m.dark}/>
                    <stop offset="0.35" stopColor={m.light}/>
                    <stop offset="0.6" stopColor={m.main}/>
                    <stop offset="1" stopColor={m.dark}/>
                </linearGradient>
                <linearGradient id={`${uid}-shine`} x1="0" x2="1" y1="0" y2="0">
                    <stop offset="0" stopColor="#fff" stopOpacity="0"/>
                    <stop offset="0.5" stopColor="#fff" stopOpacity="0.75"/>
                    <stop offset="1" stopColor="#fff" stopOpacity="0"/>
                </linearGradient>
                <linearGradient id={`${uid}-laurel`} x1="0" x2="1">
                    <stop offset="0" stopColor="#3f7a2a"/>
                    <stop offset="1" stopColor={place === 1 ? '#d9b54a' : '#7fb34f'}/>
                </linearGradient>
                <clipPath id={`${uid}-cupClip`}>
                    <path d="M95 60 H225 V120 C225 175 195 205 160 212 C125 205 95 175 95 120 Z"/>
                </clipPath>
            </defs>
            <LaurelBranch gradient={`${uid}-laurel`}/>
            <g transform="translate(320 0) scale(-1 1)"><LaurelBranch gradient={`${uid}-laurel`}/></g>
            {/* Handles */}
            <path d="M95 78 C55 78 55 140 102 150" fill="none" stroke={`url(#${uid}-cup)`} strokeWidth="12" strokeLinecap="round"/>
            <path d="M225 78 C265 78 265 140 218 150" fill="none" stroke={`url(#${uid}-cup)`} strokeWidth="12" strokeLinecap="round"/>
            {/* Cup */}
            <path d="M95 60 H225 V120 C225 175 195 205 160 212 C125 205 95 175 95 120 Z" fill={`url(#${uid}-cup)`}/>
            <rect x="88" y="52" width="144" height="14" rx="5" fill={m.main} stroke={m.dark} strokeWidth="2"/>
            <g clipPath={`url(#${uid}-cupClip)`}>
                <rect className="regence-shine" x="-60" y="40" width="50" height="190" fill={`url(#${uid}-shine)`} transform="skewX(-18)"/>
            </g>
            {/* Star and place */}
            <circle cx="160" cy="128" r="30" fill={m.dark} opacity="0.35"/>
            <text x="160" y="142" textAnchor="middle" fontSize="40" fontWeight="800" fill={m.light}
                  fontFamily="Georgia, 'Times New Roman', serif">{place}</text>
            {/* Stem and base */}
            <rect x="150" y="210" width="20" height="38" fill={`url(#${uid}-cup)`}/>
            <rect x="118" y="246" width="84" height="16" rx="4" fill={`url(#${uid}-cup)`}/>
            <rect x="104" y="262" width="112" height="26" rx="5" fill={m.dark}/>
            <rect x="112" y="268" width="96" height="14" rx="3" fill={m.main} opacity="0.85"/>
        </svg>
    );
}
