// --- FILE: frontend/src/components/profile/ratingTrend.ts ---
// The rating trend of one category on the profile's rating cards (task 44.2): the change over the latest games and a
// small line of the rating through them. Pure rules over the points GET /profile/<name>/rating-history returns
// (services/profile.ts, oldest first; a point is the rating after a game, a refund or a forfeit, with its change);
// RatingCards.tsx draws them.

import type {RatingPoint} from '../../services/profile';

/** How many of the latest games a card's line and its change cover: enough to show a direction, few enough to load. */
export const TREND_GAMES = 20;
/** The line's box in SVG units; the card draws the line in a box of this size. */
export const SPARK_WIDTH = 120;
export const SPARK_HEIGHT = 36;
/** Room above the highest and below the lowest point, so the stroke of an extreme point is not cut off. */
const SPARK_PAD = 3;

export interface RatingTrend {
    /** The change over the covered games: the rating after the last of them minus the rating before the first. */
    change: number;
    /** How many games (points) the change and the line cover, up to TREND_GAMES. */
    games: number;
    /** SVG polyline points from the rating before the first covered game to the rating after the last. */
    line: string;
}

/** The trend of the latest TREND_GAMES points; null while the category has none (no rated game yet). */
export function ratingTrend(points: readonly RatingPoint[]): RatingTrend | null {
    const recent = points.slice(-TREND_GAMES);
    if (recent.length === 0) return null;
    // The rating before the first covered game starts the line: one game is already a line of two points.
    const start = recent[0].rating - recent[0].delta;
    const end = recent[recent.length - 1].rating;
    return {change: end - start, games: recent.length, line: sparkline([start, ...recent.map((point) => point.rating)])};
}

/** Polyline points of the values in the SPARK box: left to right, a higher value higher up; a flat run is a level line. */
export function sparkline(values: readonly number[]): string {
    if (values.length < 2) return '';
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = max - min;
    const inner = SPARK_HEIGHT - 2 * SPARK_PAD;
    return values.map((value, index) => {
        const x = Math.round((index * SPARK_WIDTH) / (values.length - 1));
        const y = span === 0 ? SPARK_HEIGHT / 2 : Math.round(SPARK_PAD + ((max - value) * inner) / span);
        return `${x},${y}`;
    }).join(' ');
}
