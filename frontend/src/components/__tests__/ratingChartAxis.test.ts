// Axis labels of the profile rating chart (ratingChartAxis.ts): a day is labelled once at its first game, a single-day
// history is labelled by times, and a long history is thinned to MAX_AXIS_TICKS labels.

import {describe, expect, it} from 'vitest';
import {MAX_AXIS_TICKS, ratingAxis, type AxisPoint} from '../ratingChartAxis';

const point = (day: number, time: string): AxisPoint => ({
    dayKey: `2026-11-${String(day).padStart(2, '0')}`, date: `${day} Nov`, time,
});

describe('ratingAxis', () => {
    it('several games of one day get one label, at the first of them', () => {
        const axis = ratingAxis([point(1, '10:00'), point(1, '11:00'), point(2, '09:00'), point(2, '20:00')]);
        expect(axis.ticks).toEqual([0, 2]);
        expect(axis.ticks.map(axis.label)).toEqual(['1 Nov', '2 Nov']);
    });

    it('when every game is from one day, the labels are the times', () => {
        const axis = ratingAxis([point(5, '10:00'), point(5, '10:20'), point(5, '11:45')]);
        expect(axis.ticks).toEqual([0, 1, 2]);
        expect(axis.ticks.map(axis.label)).toEqual(['10:00', '10:20', '11:45']);
    });

    it('a long history keeps at most MAX_AXIS_TICKS labels, starting from the first day', () => {
        const points = Array.from({length: 30}, (_, i) => point(i + 1, '12:00'));
        const axis = ratingAxis(points);
        expect(axis.ticks.length).toBeLessThanOrEqual(MAX_AXIS_TICKS);
        expect(axis.ticks[0]).toBe(0);
        expect(new Set(axis.ticks.map(axis.label)).size).toBe(axis.ticks.length);
    });

    it('an unknown position and an empty history give no labels', () => {
        expect(ratingAxis([]).ticks).toEqual([]);
        expect(ratingAxis([point(1, '10:00')]).label(5)).toBe('');
    });
});
