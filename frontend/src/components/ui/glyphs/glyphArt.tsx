// Artwork of the regence colour glyphs (owner request 30.11.2026): one small coloured picture per function of the site, so
// that a menu entry or a card says what lies behind it before the label is read. Our own drawings, made for this project
// (no third-party icon set, no copied artwork; ATTRIBUTION.md, "Interface glyphs").
//
// Style rules, the same for every glyph so the set reads as one family:
//   - a 32 x 32 canvas, the subject inside 2..30, centred;
//   - flat colour from GLYPH_PALETTE with one darker tone for depth and, where it helps, a soft white highlight;
//   - a warm dark outline (INK, 1.5 units, round joins) around every shape, so a glyph stays crisp on the dark wood
//     background and at 18 px; details inside a shape have no outline (stroke="none");
//   - one metaphor per function, taken from the chess world or from everyday objects (a stopwatch for a timed run, a
//     lifebuoy for "Save the game"), never text or letters, so a glyph means the same in every language.
// A new glyph is one entry in GLYPH_ART; its name joins GlyphName automatically. Drawn by Glyph.tsx.

import type {ReactElement} from 'react';

/** Outline colour of every shape: a warm near-black that matches the wood theme better than pure black. */
export const INK = '#24160D';
/** Outline width in canvas units (1/32 of the glyph size). */
export const OUTLINE = 1.5;

/** The colours of the set: a main tone and a darker tone for each hue. */
export const GLYPH_PALETTE = {
    cream: '#F7ECD6', creamDark: '#DCC6A0',
    wood: '#C08A55', woodDark: '#8A5A32', woodDeep: '#4A2E1A',
    red: '#E2533F', redDark: '#B53A2B',
    orange: '#F28C28', orangeDark: '#C86A12',
    gold: '#F6C445', goldDark: '#D39A1E',
    green: '#4DB76A', greenDark: '#2F8A4A', greenBoard: '#2F6B4F',
    teal: '#2DB5A8', tealDark: '#1E8A80',
    blue: '#4A90E2', blueDark: '#2F6DB5', sky: '#BFE3F5',
    violet: '#8E6BE8', violetDark: '#6648BF',
    pink: '#EC6FA8',
    steel: '#C3CED9', steelDark: '#8796A6', slate: '#3B4A5A',
    sand: '#E8BE84', sandDark: '#B98451',
    bronze: '#CD8A4E',
    white: '#FFFFFF',
} as const;

const P = GLYPH_PALETTE;
const NONE = 'none';

/** Points of a star or a burst: `n` rays between the outer and the inner radius, the first ray pointing up. */
function starPoints(cx: number, cy: number, outer: number, inner: number, n: number): string {
    const points: string[] = [];
    for (let i = 0; i < n * 2; i += 1) {
        const radius = i % 2 === 0 ? outer : inner;
        const angle = (Math.PI * i) / n - Math.PI / 2;
        points.push(`${(cx + radius * Math.cos(angle)).toFixed(2)},${(cy + radius * Math.sin(angle)).toFixed(2)}`);
    }
    return points.join(' ');
}

/**
 * A small chessboard of n x n squares (n odd, so all four corners are light and the dark squares never cross the
 * rounded corners).
 */
function checker(x: number, y: number, size: number, n = 3, light: string = P.cream, dark: string = P.wood): ReactElement {
    const cell = size / n;
    const squares: ReactElement[] = [];
    for (let row = 0; row < n; row += 1) {
        for (let col = 0; col < n; col += 1) {
            if ((row + col) % 2 === 1) {
                squares.push(<rect key={`${row}-${col}`} x={x + col * cell} y={y + row * cell} width={cell} height={cell}
                                   fill={dark} stroke={NONE}/>);
            }
        }
    }
    return (
        <g>
            <rect x={x} y={y} width={size} height={size} rx={1.2} fill={light} stroke={NONE}/>
            {squares}
            <rect x={x} y={y} width={size} height={size} rx={1.2} fill={NONE}/>
        </g>
    );
}

/** A pawn standing on `baseline`, centred on `x`; `scale` 1 is 16 units tall. The outline keeps the set's width. */
function pawn(x: number, baseline: number, scale: number, fill: string): ReactElement {
    return (
        <g transform={`translate(${x - 6 * scale} ${baseline - 16 * scale}) scale(${scale})`} strokeWidth={OUTLINE / scale}>
            <circle cx={6} cy={3.6} r={3.1} fill={fill}/>
            <path fill={fill} d="M1.2 16H10.8V14.6C10.8 13.6 10.1 12.9 9.1 12.9H8.7L7.7 8.1H8.6C9.2 8.1 9.6 7.7 9.6 7.1C9.6 6.6 9.2 6.2 8.6 6.2H3.4C2.8 6.2 2.4 6.6 2.4 7.1C2.4 7.7 2.8 8.1 3.4 8.1H4.3L3.3 12.9H2.9C1.9 12.9 1.2 13.6 1.2 14.6Z"/>
        </g>
    );
}

/** A ring (outer circle minus inner circle) as one path with an even-odd fill. */
function ring(cx: number, cy: number, outer: number, inner: number): string {
    const circle = (r: number) => `M${cx - r} ${cy}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0Z`;
    return `${circle(outer)}${circle(inner)}`;
}

/** A soft highlight stroke: light falls from the top left on every glyph. */
function shine(d: string, width = 1.4): ReactElement {
    return <path d={d} fill={NONE} stroke={P.white} strokeOpacity={0.55} strokeWidth={width}/>;
}

/** A pole or a branch: a coloured line with the ink outline on both sides, so it stays visible on a dark background. */
function stick(d: string, color: string, width = 2): ReactElement {
    return (
        <g fill={NONE}>
            <path d={d} stroke={INK} strokeWidth={width + OUTLINE * 2}/>
            <path d={d} stroke={color} strokeWidth={width}/>
        </g>
    );
}

/** An arrow from (x1, y1) to (x2, y2) with a filled head, as drawn on an analysis board. */
function arrow(x1: number, y1: number, x2: number, y2: number, color: string): ReactElement {
    const angle = Math.atan2(y2 - y1, x2 - x1);
    const head = 5.5;
    const back = (spread: number) => {
        const a = angle + Math.PI + spread;
        return `${(x2 + head * Math.cos(a)).toFixed(2)},${(y2 + head * Math.sin(a)).toFixed(2)}`;
    };
    const shaftX = x2 - head * 0.8 * Math.cos(angle);
    const shaftY = y2 - head * 0.8 * Math.sin(angle);
    return (
        <g>
            {stick(`M${x1} ${y1}L${shaftX.toFixed(2)} ${shaftY.toFixed(2)}`, color, 2.6)}
            <polygon points={`${x2},${y2} ${back(0.5)} ${back(-0.5)}`} fill={color}/>
        </g>
    );
}

/** An exclamation mark ("a tactic is here") in white, centred on x. */
function bang(x: number, top: number, height: number): ReactElement {
    const w = height * 0.3;
    return (
        <g stroke={NONE} fill={P.white}>
            <rect x={x - w / 2} y={top} width={w} height={height * 0.66} rx={w / 2}/>
            <circle cx={x} cy={top + height * 0.88} r={w * 0.62}/>
        </g>
    );
}

/** One laurel branch along the left side of a circle around (16, 16); mirrored for the right side. */
function laurel(mirror: boolean): ReactElement {
    const leaves: ReactElement[] = [];
    for (let i = 0; i < 5; i += 1) {
        const angle = (112 + i * 32) * (Math.PI / 180);
        const x = 16 + 11 * Math.cos(angle);
        const y = 16.5 + 11 * Math.sin(angle);
        const tilt = (angle * 180) / Math.PI + 90 - 25;
        leaves.push(<ellipse key={i} cx={x.toFixed(2)} cy={y.toFixed(2)} rx={4} ry={2.1} fill={i % 2 ? P.green : P.greenDark}
                             transform={`rotate(${tilt.toFixed(1)} ${x.toFixed(2)} ${y.toFixed(2)})`}/>);
    }
    return <g transform={mirror ? 'translate(32 0) scale(-1 1)' : undefined}>{leaves}</g>;
}

/** The king used by the mate glyph: drawn upright on a 32 canvas, base at y = 28. */
function king(fill: string): ReactElement {
    return (
        <g fill={fill}>
            <path d="M14.9 2H17.1V3.6H19V5.8H17.1V8H14.9V5.8H13V3.6H14.9Z"/>
            <path d="M10.5 9.6C13 7.4 19 7.4 21.5 9.6L19.6 14H12.4Z"/>
            <path d="M13 16H19L21 24H11Z"/>
            <rect x={11.3} y={13.8} width={9.4} height={2.4} rx={1}/>
            <rect x={9} y={24} width={14} height={4} rx={1.5}/>
        </g>
    );
}

/** Every glyph of the set by name. */
export const GLYPH_ART = {
    // --- Header groups ---------------------------------------------------------------------------------------------
    /** Play: a knight on its plinth. */
    knight: (
        <g>
            <rect x={8} y={25} width={16} height={4} rx={1.5} fill={P.gold}/>
            <path fill={P.cream} d="M10 25C10 20 12.5 17.5 15 15.5L13 15.8C11.6 16 10.4 16.9 9.5 18L7.8 16.6C7.2 16.1 7.1 15.2 7.6 14.6L12 8.8C13 7.5 14 6.6 15 6L15.3 3.6L17.6 5.4C21.8 6.4 24.5 10 24.5 15.5C24.5 19 23.5 22 23 25Z"/>
            <path stroke={NONE} fill={P.creamDark} d="M19.5 7C22.5 8.8 23.8 12 23.8 15.5C23.8 19 23 22 22.6 24.3H20.6C21 21 21.6 18 21.3 14.5C21 11 20.4 8.8 19.5 7Z"/>
            <circle cx={14.6} cy={10} r={1.1} fill={INK} stroke={NONE}/>
        </g>
    ),
    /** Puzzles: a burst with "!" - a tactic is waiting to be found. */
    burst: (
        <g>
            <polygon points={starPoints(16, 16, 14, 9.5, 9)} fill={P.orange}/>
            <circle cx={16} cy={16} r={7.4} fill={P.orangeDark} stroke={NONE} opacity={0.35}/>
            {bang(16, 8.5, 15)}
        </g>
    ),
    /** School: a chalkboard on its stand with a move drawn in chalk. */
    chalkboard: (
        <g>
            <path d="M10 23L8 29M22 23L24 29" stroke={P.woodDark} strokeWidth={2.4}/>
            <rect x={3} y={4} width={26} height={19} rx={2} fill={P.wood}/>
            <rect x={5.5} y={6.5} width={21} height={14} rx={1} fill={P.greenBoard}/>
            <path d="M9 17.5C11 11.5 15 10.5 20 12.2" fill={NONE} stroke={P.white} strokeWidth={1.6}/>
            <path d="M17.6 10.2L20.4 12.4L17.9 14.7" fill={NONE} stroke={P.white} strokeWidth={1.6}/>
            <circle cx={9} cy={17.6} r={1.3} fill={P.gold} stroke={NONE}/>
        </g>
    ),
    /** Trainers: steps going up with a pawn on the top step - training is a climb. */
    stairs: (
        <g>
            <path d="M3 28V23H10V18H17V13H29V28Z" fill={P.wood}/>
            <path d="M3.7 23.6H9.4M10.7 18.6H16.4M17.7 13.6H28.3" stroke={P.white} strokeOpacity={0.5} strokeWidth={1.2}/>
            <path d="M10 23V28M17 18V28" stroke={P.woodDark} strokeWidth={1.2}/>
            {pawn(23, 13, 0.62, P.gold)}
            <path d="M5 17L9 13M9 13H6.2M9 13V15.8" fill={NONE} stroke={P.green} strokeWidth={1.8}/>
        </g>
    ),
    /** Watch / live games: a screen with a pawn and a red "live" light. */
    screen: (
        <g>
            <path d="M12 24L10.5 28.5H21.5L20 24Z" fill={P.steelDark}/>
            <rect x={3} y={5} width={26} height={19} rx={3} fill={P.slate}/>
            <rect x={5.8} y={7.8} width={20.4} height={13.4} rx={1.5} fill={P.sky} stroke={NONE}/>
            {pawn(13, 20, 0.62, P.cream)}
            <circle cx={23.2} cy={11} r={2.2} fill={P.red}/>
        </g>
    ),
    /** Community: three pawns of three colours standing together. */
    pawns: (
        <g>
            {pawn(9.5, 25, 0.8, P.blue)}
            {pawn(22.5, 25, 0.8, P.green)}
            {pawn(16, 29.5, 0.95, P.gold)}
        </g>
    ),
    /** Tools: a toolbox. */
    toolbox: (
        <g>
            <path d="M11 12V8.5A1.5 1.5 0 0 1 12.5 7H19.5A1.5 1.5 0 0 1 21 8.5V12" fill={NONE} stroke={INK} strokeWidth={2.4}/>
            <rect x={3} y={12} width={26} height={16} rx={2} fill={P.red}/>
            <rect x={3} y={12} width={26} height={5.5} rx={2} fill={P.redDark}/>
            <rect x={13.5} y={15} width={5} height={5} rx={1} fill={P.gold}/>
            {shine('M5.5 21V25')}
        </g>
    ),

    // --- Play --------------------------------------------------------------------------------------------------------
    /** New game: a board with a green "start" button. */
    newGame: (
        <g>
            {checker(3, 3, 20)}
            <circle cx={23} cy={23} r={7} fill={P.green}/>
            <path d="M21 19.6L27 23L21 26.4Z" fill={P.white} stroke={NONE}/>
        </g>
    ),
    /** Tournaments: a cup. */
    trophy: (
        <g>
            <path d="M10 7.5H6.5C6.5 11.5 8 13.5 10.8 14M22 7.5H25.5C25.5 11.5 24 13.5 21.2 14" fill={NONE} stroke={INK} strokeWidth={2.2}/>
            <path d="M10 7.5H6.5C6.5 11.5 8 13.5 10.8 14M22 7.5H25.5C25.5 11.5 24 13.5 21.2 14" fill={NONE} stroke={P.gold} strokeWidth={0.8}/>
            <rect x={14.3} y={18} width={3.4} height={4.5} fill={P.goldDark}/>
            <path d="M10 4.5H22V11C22 15.5 19.5 18.5 16 18.5S10 15.5 10 11Z" fill={P.gold}/>
            <rect x={10} y={22.5} width={12} height={5.5} rx={1} fill={P.wood}/>
            <rect x={12.8} y={24} width={6.4} height={2.4} fill={P.gold} stroke={NONE}/>
            {shine('M12.6 7V11C12.6 13 13.3 14.6 14.5 15.4')}
        </g>
    ),
    /** Arenas: an amphitheatre with a pennant - a non-stop tournament anyone may join. */
    arena: (
        <g>
            {stick('M16 11V3.5', P.wood, 1.4)}
            <path d="M16 3.8L22.5 5.8L16 7.8Z" fill={P.red}/>
            <rect x={2.5} y={11} width={27} height={17} rx={1} fill={P.sand}/>
            <rect x={2.5} y={11} width={27} height={3.5} rx={1} fill={P.sandDark}/>
            <path d="M5.5 28V21.5a2.5 2.5 0 0 1 5 0V28M13.5 28V21.5a2.5 2.5 0 0 1 5 0V28M21.5 28V21.5a2.5 2.5 0 0 1 5 0V28" fill={P.woodDeep}/>
            <path d="M5.5 17.5h21" stroke={P.sandDark} strokeWidth={1.2}/>
        </g>
    ),
    /** Time machine: an hourglass with a "back in time" arrow. */
    hourglass: (
        <g>
            <path d="M10 6H22C22 11 18 13.5 18 16S22 21 22 26H10C10 21 14 18.5 14 16S10 11 10 6Z" fill={P.sky}/>
            <path d="M12.2 8.5H19.8C19.4 11 17 12.6 16 14C15 12.6 12.6 11 12.2 8.5Z" fill={P.gold} stroke={NONE}/>
            <path d="M11.5 24.5C12 21.6 15 20.6 16 19.2C17 20.6 20 21.6 20.5 24.5Z" fill={P.gold} stroke={NONE}/>
            <rect x={7.5} y={3} width={17} height={3.2} rx={1.2} fill={P.wood}/>
            <rect x={7.5} y={25.8} width={17} height={3.2} rx={1.2} fill={P.wood}/>
            <circle cx={25} cy={23.5} r={5.5} fill={P.violet}/>
            <path d="M22.6 23.8A2.6 2.6 0 1 0 23.8 21.4" fill={NONE} stroke={P.white} strokeWidth={1.4}/>
            <path d="M23.1 19.9L24 21.6L22.2 22.3" fill={NONE} stroke={P.white} strokeWidth={1.2}/>
        </g>
    ),
    /** Masters of the past: an old portrait in an oval gold frame. */
    portrait: (
        <g>
            <ellipse cx={16} cy={16} rx={11.5} ry={13.5} fill={P.gold}/>
            <ellipse cx={16} cy={16} rx={8.3} ry={10.3} fill={P.woodDeep}/>
            <circle cx={16} cy={12.5} r={3.6} fill={P.sand} stroke={NONE}/>
            <path d="M9.6 23.2C10 18.8 12.8 17.3 16 17.3S22 18.8 22.4 23.2C20.6 25.2 18.4 26 16 26S11.4 25.2 9.6 23.2Z" fill={P.sand} stroke={NONE}/>
            <ellipse cx={16} cy={16} rx={8.3} ry={10.3} fill={NONE}/>
            {shine('M7.2 11.5C7.8 8.5 9.6 6 12 4.8')}
        </g>
    ),
    /** Chess960: shuffle arrows - the pieces start in a random order. */
    shuffle: (
        <g>
            <rect x={3} y={3} width={26} height={26} rx={6} fill={P.teal}/>
            <path d="M7.5 11H11.5C16 11 16 21 20.5 21H24.5M7.5 21H11.5C16 21 16 11 20.5 11H24.5" fill={NONE} stroke={P.white} strokeWidth={2.4}/>
            <path d="M21.8 8.2L24.8 11L21.8 13.8M21.8 18.2L24.8 21L21.8 23.8" fill={NONE} stroke={P.white} strokeWidth={2.2}/>
        </g>
    ),
    /** Correspondence: an envelope with a wax seal. */
    envelope: (
        <g>
            <rect x={3} y={7.5} width={26} height={18} rx={2} fill={P.cream}/>
            <path d="M3.8 8.5L16 18L28.2 8.5" fill={NONE} stroke={INK} strokeWidth={1.5}/>
            <path d="M3.8 24.6L12.5 15.5M28.2 24.6L19.5 15.5" fill={NONE} stroke={P.creamDark} strokeWidth={1.2}/>
            <circle cx={16} cy={18.3} r={3.6} fill={P.red}/>
            <circle cx={16} cy={18.3} r={1.6} fill={P.redDark} stroke={NONE}/>
        </g>
    ),
    /** Simultaneous exhibitions: one player walks along several boards. */
    simul: (
        <g>
            {checker(2, 11, 9)}
            {checker(11.5, 5, 9)}
            {checker(21, 11, 9)}
            {pawn(16, 29.5, 0.72, P.gold)}
        </g>
    ),

    // --- Puzzles -----------------------------------------------------------------------------------------------------
    /** Rated puzzles: a rating gauge. */
    gauge: (
        <g>
            <path d="M3.5 23A12.5 12.5 0 0 1 28.5 23Z" fill={P.slate}/>
            <path d="M7 23A9 9 0 0 1 10.3 16" fill={NONE} stroke={P.red} strokeWidth={2.6} strokeLinecap="butt"/>
            <path d="M10.3 16A9 9 0 0 1 21.7 16" fill={NONE} stroke={P.gold} strokeWidth={2.6} strokeLinecap="butt"/>
            <path d="M21.7 16A9 9 0 0 1 25 23" fill={NONE} stroke={P.green} strokeWidth={2.6} strokeLinecap="butt"/>
            <path d="M16 23L21.5 15" stroke={P.white} strokeWidth={2}/>
            <circle cx={16} cy={23} r={2.4} fill={P.cream}/>
            <rect x={3.5} y={23} width={25} height={4} rx={1.5} fill={P.steelDark}/>
        </g>
    ),
    /** Daily puzzle: a calendar page with a star. */
    calendar: (
        <g>
            <rect x={4} y={6} width={24} height={22} rx={3} fill={P.white}/>
            <path d="M4 12.5V9A3 3 0 0 1 7 6H25A3 3 0 0 1 28 9V12.5Z" fill={P.red}/>
            <rect x={9.4} y={3} width={2.6} height={6} rx={1.3} fill={P.steel}/>
            <rect x={20} y={3} width={2.6} height={6} rx={1.3} fill={P.steel}/>
            <polygon points={starPoints(16, 20.2, 5.8, 2.6, 5)} fill={P.gold}/>
        </g>
    ),
    /** Timed run: a stopwatch. */
    stopwatch: (
        <g>
            <rect x={13} y={2.5} width={6} height={3.5} rx={1} fill={P.steelDark}/>
            <rect x={15} y={5.5} width={2} height={2.5} fill={P.steelDark}/>
            <path d="M23.5 8.5L25.5 6.5" stroke={INK} strokeWidth={2.6}/>
            <circle cx={16} cy={18} r={11} fill={P.orange}/>
            <circle cx={16} cy={18} r={8} fill={P.cream}/>
            <path d="M16 18V10A8 8 0 0 1 23.6 15.6Z" fill={P.red} opacity={0.55} stroke={NONE}/>
            <path d="M16 18V11.5M16 18L20 20" stroke={INK} strokeWidth={1.8}/>
            <circle cx={16} cy={18} r={1.2} fill={INK} stroke={NONE}/>
        </g>
    ),
    /** Themes: labels - puzzles sorted by idea. */
    tags: (
        <g>
            <path transform="translate(4 -3)" fill={P.gold} d="M5 9A2 2 0 0 1 7 7H16.2A2 2 0 0 1 17.6 7.6L25.6 15.6A2 2 0 0 1 25.6 18.4L18 26A2 2 0 0 1 15.2 26L7.2 18A2 2 0 0 1 5 16.2Z"/>
            <path fill={P.violet} d="M3.5 11A2 2 0 0 1 5.5 9H14.7A2 2 0 0 1 16.1 9.6L24.1 17.6A2 2 0 0 1 24.1 20.4L16.5 28A2 2 0 0 1 13.7 28L5.7 20A2 2 0 0 1 3.5 18.2Z"/>
            <circle cx={8.6} cy={13.8} r={1.8} fill={P.cream}/>
        </g>
    ),
    /** Exercises from the generator: a gear with a tick. */
    gear: (
        <g>
            <polygon points={starPoints(16, 16, 13.5, 10.5, 8)} fill={P.steel} strokeLinejoin="round"/>
            <circle cx={16} cy={16} r={8.5} fill={P.steel} stroke={NONE}/>
            <circle cx={16} cy={16} r={6.5} fill={P.cream}/>
            <path d="M12.8 16.2L15.1 18.5L19.4 13.8" fill={NONE} stroke={P.green} strokeWidth={2.2}/>
        </g>
    ),
    /** Defence: a tower of a fortress. */
    tower: (
        <g>
            <path fill={P.steel} d="M8 28.5V25.5H10.2L11 14.5H9.2V6.5H12.6V9.3H14.6V6.5H17.4V9.3H19.4V6.5H22.8V14.5H21L21.8 25.5H24V28.5Z"/>
            <path d="M14 25.5V21.5a2 2 0 0 1 4 0V25.5Z" fill={P.slate}/>
            <path d="M9.2 14.5H22.8M10.6 20H21.4" stroke={P.steelDark} strokeWidth={1.2}/>
            {stick('M16 9.3V3.5', P.wood, 1.4)}
            <path d="M16 3.6L21 5.2L16 6.8Z" fill={P.blue}/>
        </g>
    ),
    /** Save the game: a lifebuoy. */
    lifebuoy: (
        <g>
            <path d={ring(16, 16, 12.5, 6)} fill={P.white} fillRule="evenodd" stroke={NONE}/>
            <circle cx={16} cy={16} r={9.25} fill={NONE} stroke={P.red} strokeWidth={6.5} strokeLinecap="butt"
                    strokeDasharray="7.265 7.265" transform="rotate(-22.5 16 16)"/>
            <path d={ring(16, 16, 12.5, 6)} fill={NONE}/>
        </g>
    ),
    /** Puzzles from your own games: a player with a "tactic" badge. */
    personal: (
        <g>
            <circle cx={13} cy={10} r={5.5} fill={P.blue}/>
            <path d="M3.5 27C3.5 20.5 7.5 17 13 17S22.5 20.5 22.5 27Z" fill={P.blue}/>
            {shine('M9.6 8.2A3.6 3.6 0 0 1 12 5.8')}
            <polygon points={starPoints(24, 22, 7, 4.8, 8)} fill={P.orange}/>
            {bang(24, 17.6, 9)}
        </g>
    ),

    // --- School ------------------------------------------------------------------------------------------------------
    /** The big course: a stack of books. */
    books: (
        <g>
            <rect x={5} y={22.5} width={22} height={5.5} rx={1} fill={P.red}/>
            <rect x={7} y={17} width={20} height={5.5} rx={1} fill={P.blue}/>
            <rect x={4} y={11.5} width={21} height={5.5} rx={1} fill={P.green}/>
            <path d="M24 23.7V26.8M25.3 18.2V21.3M23 12.7V15.8" stroke={P.cream} strokeWidth={1.4}/>
            <path d="M9 11.5V5L11 6.6L13 5V11.5" fill={P.gold}/>
        </g>
    ),
    /** Chess basics: a toy block with a pawn. */
    block: (
        <g>
            <path d="M16 3.5L28 9.5L16 15.5L4 9.5Z" fill={P.gold}/>
            <path d="M4 9.5L16 15.5V28.5L4 22.5Z" fill={P.orange}/>
            <path d="M28 9.5L16 15.5V28.5L28 22.5Z" fill={P.orangeDark}/>
            {pawn(10, 23.5, 0.5, P.cream)}
            <circle cx={22} cy={18.5} r={2.2} fill={P.cream}/>
        </g>
    ),
    /** Mating patterns: a toppled king. */
    mate: (
        <g>
            <rect x={2.5} y={26.5} width={27} height={3} rx={1.5} fill={P.wood}/>
            <g transform="translate(-3 -0.5) rotate(38 22 27.5) translate(16 28) scale(0.9) translate(-16 -28)">{king(P.red)}</g>
            <polygon points={starPoints(7, 9, 4.6, 2, 6)} fill={P.gold}/>
        </g>
    ),
    /** Endgames: a chequered finish flag. */
    finish: (
        <g>
            {stick('M7 29V4', P.wood, 2.2)}
            <rect x={7.5} y={4.5} width={20} height={13} fill={P.white}/>
            {[0, 1, 2].flatMap((row) => [0, 1, 2, 3, 4].filter((col) => (row + col) % 2 === 1).map((col) => (
                <rect key={`${row}-${col}`} x={7.5 + col * 4} y={4.5 + row * (13 / 3)} width={4} height={13 / 3} fill={P.slate}
                      stroke={NONE}/>
            )))}
            <rect x={7.5} y={4.5} width={20} height={13} fill={NONE}/>
        </g>
    ),
    /** Master games explained: a scroll with notes. */
    scroll: (
        <g>
            <rect x={7} y={5} width={18} height={22} fill={P.cream}/>
            <path d="M10.5 10H21.5M10.5 13.5H21.5M10.5 17H18" stroke={P.wood} strokeWidth={1.3}/>
            <rect x={5} y={3} width={22} height={4.5} rx={2.25} fill={P.creamDark}/>
            <rect x={5} y={24.5} width={22} height={4.5} rx={2.25} fill={P.creamDark}/>
            <circle cx={21} cy={21.5} r={2.8} fill={P.red}/>
            <path d="M19.8 24L19 27.5M22.2 24L23 27.5" stroke={P.redDark} strokeWidth={1.4}/>
        </g>
    ),
    /** Guess the master's move: a thought cloud with a question mark. */
    thought: (
        <g>
            <path fill={P.white} d="M9 21C5.5 21 3.6 18.4 4.2 15.6C4.8 13 7.2 12 9 12.4C9.6 8.2 13 6 16.6 6.6C19.6 7.1 21.6 9.1 22.2 11.2C25.6 10.8 28.2 13.2 27.7 16.4C27.2 19.2 25 21 22.4 21Z"/>
            <circle cx={9.5} cy={25} r={2} fill={P.white}/>
            <circle cx={5.8} cy={28.3} r={1.2} fill={P.white}/>
            <path d="M13.4 12.3C13.4 10.3 14.9 9.4 16.3 9.4C17.8 9.4 19 10.4 19 11.8C19 13.6 16.5 13.8 16.5 15.8" fill={NONE} stroke={P.orange} strokeWidth={2.4}/>
            <circle cx={16.5} cy={18.5} r={1.4} fill={P.orange} stroke={NONE}/>
        </g>
    ),
    /** Chess legends: a laurel wreath around a star. */
    laurel: (
        <g>
            {laurel(false)}
            {laurel(true)}
            <polygon points={starPoints(16, 15.5, 7, 3, 5)} fill={P.gold}/>
            <path d="M13 27.5L16 25.5L19 27.5" fill={NONE} stroke={P.red} strokeWidth={2}/>
        </g>
    ),
    /** Opening explorer: a compass. */
    compass: (
        <g>
            <circle cx={16} cy={16} r={13} fill={P.steelDark}/>
            <circle cx={16} cy={16} r={10.5} fill={P.cream}/>
            <path d="M16 6.5L19.2 16H12.8Z" fill={P.red}/>
            <path d="M16 25.5L19.2 16H12.8Z" fill={P.steel}/>
            <circle cx={16} cy={16} r={1.6} fill={P.gold}/>
        </g>
    ),

    // --- Trainers ----------------------------------------------------------------------------------------------------
    /** Daily workout: a clipboard with ticked tasks. */
    clipboard: (
        <g>
            <rect x={6} y={5} width={20} height={24} rx={2} fill={P.wood}/>
            <rect x={8.5} y={8} width={15} height={18.5} rx={1} fill={P.white}/>
            <rect x={12} y={3} width={8} height={4.5} rx={1.5} fill={P.steel}/>
            <path d="M10.4 12.6L11.8 14L14.3 11.2M10.4 18.1L11.8 19.5L14.3 16.7" fill={NONE} stroke={P.green} strokeWidth={1.7}/>
            <rect x={10.6} y={21.8} width={3.2} height={3.2} rx={0.6} fill={NONE} stroke={P.steelDark} strokeWidth={1.1}/>
            <path d="M16.5 12.8H21.5M16.5 18.3H21.5M16.5 23.4H21.5" stroke={P.steelDark} strokeWidth={1.3}/>
        </g>
    ),
    /** Training programmes: a map with a route to a goal. */
    map: (
        <g>
            <path d="M3.5 9L11 6L21 9L28.5 6V25L21 28L11 25L3.5 28Z" fill={P.cream}/>
            <path d="M11 6L21 9V28L11 25Z" fill={P.creamDark} stroke={NONE}/>
            <path d="M3.5 9L11 6L21 9L28.5 6V25L21 28L11 25L3.5 28Z" fill={NONE}/>
            <path d="M6.5 24C9.5 20 12.5 22.5 14.5 18C16.5 13.5 19.5 16 22.5 13" fill={NONE} stroke={P.red} strokeWidth={1.6}
                  strokeDasharray="1.6 2.2"/>
            <path d="M23.5 3.5A3.6 3.6 0 0 1 27.1 7.1C27.1 9.8 23.5 13.6 23.5 13.6S19.9 9.8 19.9 7.1A3.6 3.6 0 0 1 23.5 3.5Z" fill={P.red}/>
            <circle cx={23.5} cy={7.1} r={1.3} fill={P.white} stroke={NONE}/>
        </g>
    ),
    /** Diagnostic exam: a test sheet and a pencil. */
    exam: (
        <g>
            <rect x={4.5} y={3.5} width={17} height={24} rx={1.5} fill={P.white}/>
            <path d="M8 13H18M8 17H18M8 21H14" stroke={P.steelDark} strokeWidth={1.3}/>
            <path d="M8.2 8.2L10 10L13.4 6.4" fill={NONE} stroke={P.green} strokeWidth={1.8}/>
            <path d="M17.5 28.5L18.6 24.2L26.8 16L29.9 19.1L21.7 27.3Z" fill={P.gold}/>
            <path d="M17.5 28.5L18.6 24.2L21.7 27.3Z" fill={P.creamDark}/>
            <path d="M26.8 16L28.2 14.6A1.5 1.5 0 0 1 30.3 14.6L31.2 15.5A1.5 1.5 0 0 1 31.2 17.6L29.9 19.1Z" fill={P.pink}/>
        </g>
    ),
    /** Opening repertoire: a tree of moves. */
    tree: (
        <g>
            {stick('M16 26L9.5 16.5L6 7M9.5 16.5L13 7M16 26L22.5 16.5L22.5 7M22.5 16.5L27 9', P.wood, 1.8)}
            <circle cx={16} cy={26} r={3.2} fill={P.wood}/>
            <circle cx={9.5} cy={16.5} r={2.6} fill={P.gold}/>
            <circle cx={22.5} cy={16.5} r={2.6} fill={P.gold}/>
            <circle cx={6} cy={7} r={2.6} fill={P.green}/>
            <circle cx={13} cy={7} r={2.6} fill={P.green}/>
            <circle cx={22.5} cy={7} r={2.6} fill={P.green}/>
            <circle cx={27} cy={9} r={2.6} fill={P.green}/>
        </g>
    ),
    /** Coaches' games: a coach's whistle on a cord. */
    whistle: (
        <g>
            <path d="M8 12.5C4.5 9 6.2 3.8 11 3.8C14.8 3.8 17 6 17.5 10.5" fill={NONE} stroke={P.red} strokeWidth={2}/>
            <path d="M11 11.5H27.5A1.5 1.5 0 0 1 29 13V16.5A1.5 1.5 0 0 1 27.5 18H17Z" fill={P.steel}/>
            <circle cx={11} cy={19} r={7.5} fill={P.steel}/>
            <circle cx={11} cy={19} r={2.6} fill={P.slate}/>
            {shine('M6.2 16.6A5 5 0 0 1 8.4 14.2')}
        </g>
    ),

    // --- Watch -------------------------------------------------------------------------------------------------------
    /** Game library: a bookshelf. */
    shelf: (
        <g>
            <rect x={3} y={3.5} width={26} height={25} rx={1.5} fill={P.woodDark}/>
            <rect x={5.5} y={6} width={21} height={20} fill={P.woodDeep} stroke={NONE}/>
            <g strokeWidth={1}>
                <rect x={6.5} y={8} width={3} height={7} fill={P.red}/>
                <rect x={9.8} y={7} width={3} height={8} fill={P.blue}/>
                <rect x={13.1} y={9} width={2.6} height={6} fill={P.gold}/>
                <rect x={19} y={8} width={3} height={7} fill={P.green}/>
                <rect x={6.5} y={19} width={3.4} height={6} fill={P.teal}/>
                <rect x={10.2} y={18} width={3} height={7} fill={P.orange}/>
                <rect x={17.2} y={19.5} width={3} height={5.5} fill={P.violet}/>
                <rect x={20.5} y={18} width={3} height={7} fill={P.red}/>
            </g>
            <rect x={5.5} y={15} width={21} height={2.2} fill={P.wood}/>
            <path d="M5.5 25.8H26.5" stroke={INK}/>
        </g>
    ),

    // --- Community ---------------------------------------------------------------------------------------------------
    /** Leaderboard: a ranked list with gold, silver and bronze. */
    ranking: (
        <g>
            <circle cx={7.5} cy={8} r={3.6} fill={P.gold}/>
            <circle cx={7.5} cy={16.5} r={3.6} fill={P.steel}/>
            <circle cx={7.5} cy={25} r={3.6} fill={P.bronze}/>
            <rect x={13} y={5.8} width={16} height={4.4} rx={2.2} fill={P.cream}/>
            <rect x={13} y={14.3} width={12.5} height={4.4} rx={2.2} fill={P.cream}/>
            <rect x={13} y={22.8} width={9} height={4.4} rx={2.2} fill={P.cream}/>
        </g>
    ),
    /** Conferences: two national flags (made-up ones, so no real country is singled out). */
    flags: (
        <g>
            {stick('M6 29V3', P.wood, 1.8)}
            {stick('M19 29V9', P.wood, 1.8)}
            <rect x={7} y={3.5} width={11.5} height={8.5} fill={P.violet}/>
            <polygon points={starPoints(12.75, 7.75, 3, 1.3, 5)} fill={P.gold} stroke={NONE}/>
            <rect x={20} y={9.5} width={10} height={8} fill={P.teal}/>
            <rect x={20} y={12.4} width={10} height={2.2} fill={P.white} stroke={NONE}/>
        </g>
    ),
    /** Teams: a quartered crest. */
    crest: (
        <g>
            <path d="M16 3.5L27 7V15C27 21.5 22.5 26 16 29C9.5 26 5 21.5 5 15V7Z" fill={P.blue}/>
            <path d="M16 4L26.5 7.4V16H16Z" fill={P.gold} stroke={NONE}/>
            <path d="M5.5 16H16V28.4C10.2 25.6 5.6 21.4 5.5 16Z" fill={P.gold} stroke={NONE}/>
            <path d="M16 3.5L27 7V15C27 21.5 22.5 26 16 29C9.5 26 5 21.5 5 15V7Z" fill={NONE}/>
        </g>
    ),
    /** Clubs and coaches: a clubhouse with a pawn emblem. */
    clubhouse: (
        <g>
            <rect x={6} y={14} width={20} height={14.5} fill={P.cream}/>
            <path d="M3.5 15.5L16 4.5L28.5 15.5Z" fill={P.red}/>
            <circle cx={16} cy={11.3} r={2.4} fill={P.gold}/>
            <rect x={13.5} y={20} width={5} height={8.5} fill={P.wood}/>
            <rect x={8.5} y={18} width={3.4} height={3.4} fill={P.sky}/>
            <rect x={20.1} y={18} width={3.4} height={3.4} fill={P.sky}/>
        </g>
    ),
    /** Feed: posts one under another. */
    feed: (
        <g>
            <rect x={4} y={3.5} width={24} height={11.5} rx={2} fill={P.white}/>
            <circle cx={9} cy={9.25} r={2.6} fill={P.teal}/>
            <path d="M14 7.4H24.5M14 11H21" stroke={P.steelDark} strokeWidth={1.4}/>
            <rect x={4} y={17} width={24} height={11.5} rx={2} fill={P.white}/>
            <circle cx={9} cy={22.75} r={2.6} fill={P.orange}/>
            <path d="M14 20.9H24.5M14 24.5H19.5" stroke={P.steelDark} strokeWidth={1.4}/>
        </g>
    ),
    /** Messages: a speech bubble. */
    bubble: (
        <g>
            <path d="M6 5.5H26A3 3 0 0 1 29 8.5V19A3 3 0 0 1 26 22H14L8 27V22H6A3 3 0 0 1 3 19V8.5A3 3 0 0 1 6 5.5Z" fill={P.blue}/>
            <circle cx={10.5} cy={13.8} r={1.8} fill={P.white} stroke={NONE}/>
            <circle cx={16} cy={13.8} r={1.8} fill={P.white} stroke={NONE}/>
            <circle cx={21.5} cy={13.8} r={1.8} fill={P.white} stroke={NONE}/>
        </g>
    ),
    /** Support the project: a heart. */
    heart: (
        <g>
            <path d="M16 27.5C9 22.5 3.5 18 3.5 12C3.5 8.4 6.3 5.5 9.8 5.5C12.4 5.5 14.6 7 16 9.2C17.4 7 19.6 5.5 22.2 5.5C25.7 5.5 28.5 8.4 28.5 12C28.5 18 23 22.5 16 27.5Z" fill={P.red}/>
            {shine('M7.2 11.2C7.4 9.6 8.4 8.6 9.8 8.4', 1.8)}
        </g>
    ),

    // --- Tools -------------------------------------------------------------------------------------------------------
    /** Analysis board: a magnifier over a board. */
    magnifier: (
        <g>
            <path d="M19.4 21.6L21.6 19.4L28.6 26.4A1.55 1.55 0 0 1 28.6 28.6A1.55 1.55 0 0 1 26.4 28.6Z" fill={P.wood}/>
            <circle cx={13} cy={13} r={10} fill={P.steelDark}/>
            <circle cx={13} cy={13} r={7.6} fill={P.sky}/>
            {checker(8.6, 8.6, 8.8)}
            <circle cx={13} cy={13} r={7.6} fill={NONE}/>
        </g>
    ),
    /** Games from other sites: an arrow into a tray. */
    importGames: (
        <g>
            <path d="M3.5 19H10L12 23H20L22 19H28.5V26.5A2 2 0 0 1 26.5 28.5H5.5A2 2 0 0 1 3.5 26.5Z" fill={P.teal}/>
            <path d="M13 3.5H19V11.5H23.5L16 19L8.5 11.5H13Z" fill={P.green}/>
        </g>
    ),
    /** Shared analysis: a board with two players' arrows. */
    study: (
        <g>
            {checker(3, 3, 26, 5)}
            {arrow(8, 24, 19, 9.5, P.red)}
            {arrow(25, 24, 25, 11, P.blue)}
        </g>
    ),
} satisfies Record<string, ReactElement>;

/** Name of a glyph of the set. */
export type GlyphName = keyof typeof GLYPH_ART;
