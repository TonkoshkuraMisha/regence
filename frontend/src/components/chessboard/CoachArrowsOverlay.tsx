// --- FILE: frontend/src/components/chessboard/CoachArrowsOverlay.tsx ---
// Coach arrows over the board: green is the best move, red is the opponent's threat, blue is the idea of a move. The kinds also
// differ by their line (task 49.6, colour blindness): the best move is solid, the threat dashed, the idea dotted, and the
// legend (coachMode.legend, CoachPanel.tsx) names both the colour and the line, so red and green need not be told apart. The arrows and
// squares to highlight are sent by the server in the coach response (the coach field of the /analysis/check-move, /analysis/hint
// responses and the game review); coachArrows and coachHighlights (services/coach.ts) extract them from the response.

import type {CoachArrow, CoachArrowKind} from '../../services/coach';

/** Arrow colour by its kind; the kinds are set by the server. */
export const COACH_ARROW_COLORS: Record<CoachArrowKind, string> = {
    best: 'rgba(16, 185, 129, 0.88)',
    threat: 'rgba(244, 63, 94, 0.88)',
    idea: 'rgba(56, 189, 248, 0.88)',
};

/**
 * Arrow line by its kind (SVG stroke-dasharray in the board's 0..100 units, undefined: solid). The round caps add half the
 * stroke width (2.1) to each end of every dash, so a gap shows 2.1 narrower than written: the threat's '2.6 3.8' reads as
 * dashes of 4.7 with gaps of 1.7, visible on a phone-size board too, and the idea's zero-length dashes draw as dots.
 */
export const COACH_ARROW_DASHES: Record<CoachArrowKind, string | undefined> = {
    best: undefined,
    threat: '2.6 3.8',
    idea: '0 3.4',
};

/**
 * Centre of a square in 0..100 coordinates, taking board flipping into account; null means not a square. A function shared by all layers over
 * the board (player marks, last-move arrow, x-ray, move animation).
 */
export function squareCenter(square: string, flipped: boolean): { x: number; y: number } | null {
    if (!/^[a-h][1-8]$/.test(square)) return null;
    const file = square.charCodeAt(0) - 97;
    const rank = Number(square[1]);
    const col = flipped ? 7 - file : file;
    const row = flipped ? rank - 1 : 8 - rank;
    return {x: col * 12.5 + 6.25, y: row * 12.5 + 6.25};
}

interface Props {
    arrows: CoachArrow[];
    /** Squares the coach draws attention to (the piece to move; the target of an attack). */
    highlights?: string[];
    flipped: boolean;
    /** Marker id prefix: a page may have several boards. */
    idPrefix?: string;
}

/** Layer of coach arrows and highlighted squares; it does not intercept clicks, and is not drawn without arrows and squares. */
export function CoachArrowsOverlay({arrows, highlights = [], flipped, idPrefix = 'coach'}: Props) {
    if (arrows.length === 0 && highlights.length === 0) return null;
    return (
        <svg viewBox="0 0 100 100" className="absolute inset-0 w-full h-full z-30 pointer-events-none"
             data-testid="coach-arrows">
            <defs>
                {(Object.keys(COACH_ARROW_COLORS) as CoachArrowKind[]).map((kind) => (
                    <marker key={kind} id={`${idPrefix}-arrowhead-${kind}`} markerWidth="3.5" markerHeight="3.5"
                            refX="2.3" refY="1.75" orient="auto">
                        <polygon points="0 0, 3.5 1.75, 0 3.5" fill={COACH_ARROW_COLORS[kind]}/>
                    </marker>
                ))}
            </defs>
            {highlights.map((square) => {
                const center = squareCenter(square, flipped);
                if (!center) return null;
                return (
                    <rect key={`hl-${square}`} data-testid={`coach-highlight-${square}`}
                          x={center.x - 5.75} y={center.y - 5.75} width="11.5" height="11.5" rx="1.5"
                          fill="rgba(251, 191, 36, 0.18)" stroke="rgba(251, 191, 36, 0.9)" strokeWidth="0.9"/>
                );
            })}
            {arrows.map((arrow, idx) => {
                const start = squareCenter(arrow.from, flipped);
                const end = squareCenter(arrow.to, flipped);
                if (!start || !end) return null;
                return (
                    <line key={`${arrow.kind}-${arrow.from}-${arrow.to}-${idx}`}
                          data-testid={`coach-arrow-${arrow.kind}`}
                          x1={start.x} y1={start.y} x2={end.x} y2={end.y}
                          stroke={COACH_ARROW_COLORS[arrow.kind]} strokeWidth="2.1" strokeLinecap="round"
                          strokeDasharray={COACH_ARROW_DASHES[arrow.kind]}
                          markerEnd={`url(#${idPrefix}-arrowhead-${arrow.kind})`}/>
                );
            })}
        </svg>
    );
}
