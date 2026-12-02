// --- FILE: frontend/src/components/brand/laurel.ts ---
// The geometry of a laurel branch, shared by every wreath of the site (02.12.2026, one style after the owner found the
// wreaths raw): the logo emblem (scripts/dev/build_emblem.mjs), the sponsor's wreath and the tournament cups
// (WreathBadge.tsx) and the "Chess legends" glyph (ui/glyphs/glyphArt.tsx). Pure numbers and path strings, no React,
// so the Node build script imports it too.
// A branch runs along a circular stem on the left side; the right branch is its mirror around the vertical axis.
// Leaves are lanceolate (pointed tip, rounded base, widest a third of the way up), in pairs - one outside the stem,
// one inside - at one fixed lean, shrinking evenly towards the tip, each overlapping the previous one the same way, and
// a terminal leaf continues the stem.

/** Parameters of a branch; angles in degrees, 90 = straight down, growing clockwise (up the left side). */
export interface LaurelSpec {
    cx: number;
    cy: number;
    radius: number;
    fromDeg: number;
    toDeg: number;
    pairs: number;
    leafLength: number;
    widthRatio: number;
    tipScale: number;
    innerScale: number;
    leanDeg: number;
    /** How many leaf tones alternate. */
    tones: number;
}

/** One placed leaf: its centre, its rotation (SVG degrees, 0 = pointing up), size and tone index. */
export interface LaurelLeaf {
    x: number;
    y: number;
    rotate: number;
    length: number;
    width: number;
    tone: number;
}

const round = (n: number) => Number(n.toFixed(3));
const rad = (deg: number) => (deg * Math.PI) / 180;

/** A lanceolate leaf pointing up (-y) from its centre: tip at -h, base at +h, widest a third above the base. */
export function leafPath(length: number, width: number): string {
    const h = length / 2;
    const w = width / 2;
    return `M0 ${round(-h)}`
        + `C${round(w * 0.55)} ${round(-h * 0.62)} ${round(w)} ${round(-h * 0.18)} ${round(w)} ${round(h * 0.2)}`
        + `C${round(w)} ${round(h * 0.62)} ${round(w * 0.45)} ${round(h)} 0 ${round(h)}`
        + `C${round(-w * 0.45)} ${round(h)} ${round(-w)} ${round(h * 0.62)} ${round(-w)} ${round(h * 0.2)}`
        + `C${round(-w)} ${round(-h * 0.18)} ${round(-w * 0.55)} ${round(-h * 0.62)} 0 ${round(-h)}Z`;
}

/** The central vein of a leaf, in the leaf's own coordinates. */
export function veinPath(length: number): string {
    return `M0 ${round(length * 0.44)}L0 ${round(-length * 0.3)}`;
}

function onStem(spec: LaurelSpec, deg: number): [number, number] {
    return [spec.cx + spec.radius * Math.cos(rad(deg)), spec.cy + spec.radius * Math.sin(rad(deg))];
}

/** The leaves of the left branch from base to tip (draw them in this order: each overlaps the previous one). */
export function laurelLeaves(spec: LaurelSpec): LaurelLeaf[] {
    const leaves: LaurelLeaf[] = [];
    for (let i = 0; i <= spec.pairs; i += 1) {
        const t = i / spec.pairs;
        const deg = spec.fromDeg + (spec.toDeg - spec.fromDeg) * t;
        const [bx, by] = onStem(spec, deg);
        const growth = deg + 180;
        const length = spec.leafLength * (1 - (1 - spec.tipScale) * t);
        const width = length * spec.widthRatio;
        if (i === spec.pairs) {
            const back = rad(growth - 90);
            leaves.push({x: round(bx + Math.cos(back) * length * 0.42), y: round(by + Math.sin(back) * length * 0.42),
                rotate: round(growth), length: round(length * 1.05), width: round(width), tone: 0});
            break;
        }
        for (const side of [1, -1]) {
            const s = side > 0 ? 1 : spec.innerScale;
            const angle = growth - side * spec.leanDeg;
            const a = rad(angle - 90);
            leaves.push({
                x: round(bx + Math.cos(a) * length * s * 0.46), y: round(by + Math.sin(a) * length * s * 0.46),
                rotate: round(angle), length: round(length * s), width: round(width * s),
                tone: (i + (side > 0 ? 0 : 1)) % spec.tones,
            });
        }
    }
    return leaves;
}

/** The stem of the left branch as an SVG arc, from a little before the first pair to the tip. */
export function laurelStem(spec: LaurelSpec): string {
    const [ax, ay] = onStem(spec, spec.fromDeg - 4);
    const [bx, by] = onStem(spec, spec.toDeg);
    return `M${round(ax)} ${round(ay)}A${spec.radius} ${spec.radius} 0 0 1 ${round(bx)} ${round(by)}`;
}
