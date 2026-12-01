// --- FILE: frontend/src/components/ratingChartAxis.ts ---
// Labels of the horizontal axis of the profile rating chart (pure rules, no React). The chart puts one point per game
// in order (`seq`), so several games of one day no longer share one label: a day is labelled once, at its first game;
// when every game is from one day, the labels are the finish times instead. At most MAX_AXIS_TICKS labels are shown,
// picked evenly, so a long history stays readable. The points come from GET /profile/<name>/rating-history
// (Profile.tsx turns them into chart points).

/** Upper bound of the axis labels: more would overlap on a phone-width chart. */
export const MAX_AXIS_TICKS = 8;

/** What the axis needs to know about a chart point. */
export interface AxisPoint {
    /** Calendar day of the game in the viewer's time zone ('2026-11-30'): games of one day share it. */
    dayKey: string;
    /** Day label ('30 Nov'). */
    date: string;
    /** Finish time ('18:05'). */
    time: string;
}

export interface RatingAxis {
    /** Positions (point indexes) that get a label. */
    ticks: number[];
    /** The label of a position; positions without a tick are never asked for. */
    label: (seq: number) => string;
}

/** Picks at most `max` items evenly, always keeping the first. */
function thinOut(positions: number[], max: number): number[] {
    if (positions.length <= max) return positions;
    const step = Math.ceil(positions.length / max);
    return positions.filter((_, i) => i % step === 0);
}

/** Axis labels: one per day (at its first game), or finish times when every game is from one day. */
export function ratingAxis(points: AxisPoint[], max: number = MAX_AXIS_TICKS): RatingAxis {
    const oneDay = points.every((p) => p.dayKey === points[0]?.dayKey);
    const candidates = points
        .map((p, i) => (oneDay || i === 0 || p.dayKey !== points[i - 1].dayKey ? i : -1))
        .filter((i) => i >= 0);
    return {
        ticks: thinOut(candidates, max),
        label: (seq) => {
            const point = points[seq];
            if (!point) return '';
            return oneDay ? point.time : point.date;
        },
    };
}
