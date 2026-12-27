// The rating trend rules of the profile's rating cards (task 44.2): the change over the latest games and their line.

import {describe, expect, it} from 'vitest';
import type {RatingPoint} from '../../../services/profile';
import {ratingTrend, sparkline, SPARK_HEIGHT, SPARK_WIDTH, TREND_GAMES} from '../ratingTrend';

function point(rating: number, delta: number): RatingPoint {
    return {game_id: rating, finished_at: '2026-12-01T10:00:00+00:00', rating, delta, kind: 'game'};
}

describe('ratingTrend', () => {
    it('no rated game - no trend', () => {
        expect(ratingTrend([])).toBeNull();
    });

    it('one game is already a line: from the rating before it to the rating after it', () => {
        const trend = ratingTrend([point(1508, 8)])!;
        expect(trend).toMatchObject({change: 8, games: 1});
        expect(trend.line).toBe(`0,${SPARK_HEIGHT - 3} ${SPARK_WIDTH},3`);
    });

    it('the change covers only the latest TREND_GAMES games, counted from the rating before the first of them', () => {
        // 30 games, each +2, from 1500: the latest 20 start at 1500 + 10 * 2 = 1520 and end at 1560.
        const points = Array.from({length: 30}, (_, index) => point(1500 + (index + 1) * 2, 2));
        const trend = ratingTrend(points)!;
        expect(trend.games).toBe(TREND_GAMES);
        expect(trend.change).toBe(40);
        expect(trend.line.split(' ')).toHaveLength(TREND_GAMES + 1);
    });

    it('a loss shows as a negative change, a refund point counts like a game', () => {
        const trend = ratingTrend([point(1490, -10), {...point(1500, 10), kind: 'compensation', game_id: null}, point(1494, -6)])!;
        expect(trend.change).toBe(1494 - 1500);
    });
});

describe('sparkline', () => {
    it('spreads the values over the box, the highest at the top', () => {
        expect(sparkline([1500, 1530, 1510])).toBe(`0,${SPARK_HEIGHT - 3} 60,3 ${SPARK_WIDTH},${Math.round(3 + 20 * 30 / 30)}`);
    });

    it('a flat run is a level line through the middle, one value is no line', () => {
        expect(sparkline([1500, 1500, 1500])).toBe(`0,${SPARK_HEIGHT / 2} 60,${SPARK_HEIGHT / 2} ${SPARK_WIDTH},${SPARK_HEIGHT / 2}`);
        expect(sparkline([1500])).toBe('');
    });
});
