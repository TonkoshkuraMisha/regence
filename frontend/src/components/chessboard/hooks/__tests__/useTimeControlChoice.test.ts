// The time control choice of the board (task 48.13, step 19): the default preset, a preset and a manual option picked in
// the picker, and a control applied from minutes and seconds (a resumed bot game, a tournament game) - the manual option
// of its category with those exact minutes and increment.

import {act, renderHook} from '@testing-library/react';
import {describe, expect, it} from 'vitest';
import {ALL_TIME_CONTROLS, DEFAULT_TIME_CONTROL} from '../../../../config/timeControls';
import {manualControlFor, useTimeControlChoice} from '../useTimeControlChoice';

const manualOf = (category: string) => ALL_TIME_CONTROLS.find((o) => o.isManual && o.category === category)!;
const preset = ALL_TIME_CONTROLS.find((o) => !o.isManual && o.id !== DEFAULT_TIME_CONTROL.id)!;

describe('manualControlFor', () => {
    it('finds the manual option of the category the control falls in', () => {
        expect(manualControlFor(1, 0)).toBe(manualOf('bullet'));
        expect(manualControlFor(3, 2)).toBe(manualOf('blitz'));
        expect(manualControlFor(15, 10)).toBe(manualOf('rapid'));
        expect(manualControlFor(90, 30)).toBe(manualOf('classical'));
    });
});

describe('useTimeControlChoice', () => {
    it('starts with the default preset and gives its minutes and increment', () => {
        const {result} = renderHook(() => useTimeControlChoice());
        expect(result.current.selected).toBe(DEFAULT_TIME_CONTROL);
        expect(result.current.baseMinutes).toBe(DEFAULT_TIME_CONTROL.base);
        expect(result.current.incSeconds).toBe(DEFAULT_TIME_CONTROL.inc);
    });

    it('a picked preset gives its own control, whatever the manual fields hold', () => {
        const {result} = renderHook(() => useTimeControlChoice());
        act(() => result.current.setManualBaseMinutes(42));
        act(() => result.current.pick(preset));
        expect(result.current.selected).toBe(preset);
        expect([result.current.baseMinutes, result.current.incSeconds]).toEqual([preset.base, preset.inc]);
        expect(result.current.manualBaseMinutes).toBe(42);
    });

    it('a picked manual option starts from its own control and then follows the fields', () => {
        const {result} = renderHook(() => useTimeControlChoice());
        const manual = manualOf('rapid');
        act(() => result.current.pick(manual));
        expect(result.current.manualBaseMinutes).toBe(Math.max(1, Math.round(manual.base)));
        expect(result.current.manualIncSeconds).toBe(manual.inc);
        act(() => {
            result.current.setManualBaseMinutes(12);
            result.current.setManualIncSeconds(7);
        });
        expect([result.current.baseMinutes, result.current.incSeconds]).toEqual([12, 7]);
    });

    it('an applied control is the manual option of its category with exactly those minutes and increment', () => {
        const {result} = renderHook(() => useTimeControlChoice());
        act(() => result.current.applyControl(180000 / 60000, 2000 / 1000));     // a 3+2 tournament game
        expect(result.current.selected).toBe(manualOf('blitz'));
        expect([result.current.baseMinutes, result.current.incSeconds]).toEqual([3, 2]);
        act(() => result.current.applyControl(0.5, 0));                          // a resumed half-minute bot game
        expect(result.current.selected).toBe(manualOf('bullet'));
        expect([result.current.baseMinutes, result.current.incSeconds]).toEqual([0.5, 0]);
    });
});
