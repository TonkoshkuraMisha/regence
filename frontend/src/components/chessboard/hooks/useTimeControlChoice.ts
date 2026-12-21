// The time control chosen for the next game on the board (task 48.13, step 19): a preset, or the manual option of a
// category with its own minutes and increment. The minutes and increment the game starts with are the preset's or the
// manual ones. applyControl sets a control given in minutes and seconds - a resumed bot game, a tournament game - as the
// manual option of its category (the same rule as the server's, timeControlCategory); pick takes an option of the
// picker. The options come from config/timeControls.ts; nothing is saved between visits.

import {useCallback, useState} from 'react';
import {ALL_TIME_CONTROLS, controlMs, DEFAULT_TIME_CONTROL, timeControlCategory} from '../../../config/timeControls';
import type {TimeControlOption} from '../../../config/timeControls';

/** The manual minutes and increment before the player changes them. */
const DEFAULT_MANUAL_BASE_MINUTES = 5;
const DEFAULT_MANUAL_INC_SECONDS = 3;

/** The manual option of the category a control falls in; undefined when the catalog has none for it. */
export function manualControlFor(baseMinutes: number, incSeconds: number): TimeControlOption | undefined {
    const {baseMs, incrementMs} = controlMs(baseMinutes, incSeconds);
    const category = timeControlCategory(baseMs, incrementMs);
    return ALL_TIME_CONTROLS.find((option) => option.isManual && option.category === category);
}

/** The chosen time control, the minutes and increment it gives, and the ways to change it. */
export interface TimeControlChoice {
    selected: TimeControlOption;
    manualBaseMinutes: number;
    manualIncSeconds: number;
    /** The minutes each side starts with and the increment per move of the chosen control. */
    baseMinutes: number;
    incSeconds: number;
    setManualBaseMinutes: (minutes: number) => void;
    setManualIncSeconds: (seconds: number) => void;
    applyControl: (baseMinutes: number, incSeconds: number) => void;
    pick: (option: TimeControlOption) => void;
}

export function useTimeControlChoice(): TimeControlChoice {
    const [selected, setSelected] = useState<TimeControlOption>(DEFAULT_TIME_CONTROL);
    const [manualBaseMinutes, setManualBaseMinutes] = useState<number>(DEFAULT_MANUAL_BASE_MINUTES);
    const [manualIncSeconds, setManualIncSeconds] = useState<number>(DEFAULT_MANUAL_INC_SECONDS);

    const applyControl = useCallback((baseMinutes: number, incSeconds: number) => {
        const manual = manualControlFor(baseMinutes, incSeconds);
        if (manual) setSelected(manual);
        setManualBaseMinutes(baseMinutes);
        setManualIncSeconds(incSeconds);
    }, []);

    // A manual option starts from its own minutes and increment (whole minutes, at least one).
    const pick = useCallback((option: TimeControlOption) => {
        setSelected(option);
        if (option.isManual) {
            setManualBaseMinutes(Math.max(1, Math.round(option.base)));
            setManualIncSeconds(option.inc);
        }
    }, []);

    return {
        selected, manualBaseMinutes, manualIncSeconds,
        baseMinutes: selected.isManual ? manualBaseMinutes : selected.base,
        incSeconds: selected.isManual ? manualIncSeconds : selected.inc,
        setManualBaseMinutes, setManualIncSeconds, applyControl, pick,
    };
}
