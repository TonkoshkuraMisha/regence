// Time control picker (TimeControlPicker): every option is on screen at once (a grid by category, no drop-down list),
// choosing an option, the chosen one's full name, blocking when a game is assigned and manual setting of minutes and
// increment clamped to the allowed limits.

import {fireEvent, render, screen} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {TimeControlPicker} from '../TimeControlPicker';
import type {TimeControlPickerProps} from '../TimeControlPicker';
import {TIME_CONTROLS} from '../../../config/timeControls';

const ALL = TIME_CONTROLS.flatMap((g) => g.options);
const PRESET = ALL.find((o) => !o.isManual)!;
const MANUAL = ALL.find((o) => o.isManual)!;

function setup(over: Partial<TimeControlPickerProps> = {}) {
    const props: TimeControlPickerProps = {
        selectedTimeControl: PRESET, manualBaseMinutes: 7, manualIncSeconds: 4,
        onManualBaseMinutesChange: vi.fn(), onManualIncSecondsChange: vi.fn(),
        onSelect: vi.fn(), disabled: false, ...over,
    };
    render(<TimeControlPicker {...props}/>);
    return props;
}

describe('TimeControlPicker', () => {
    it('shows every category and every option at once, the chosen one checked', () => {
        setup();
        for (const g of TIME_CONTROLS) expect(screen.getByText(g.title)).toBeInTheDocument();
        expect(screen.getAllByRole('radio')).toHaveLength(ALL.length);
        expect(screen.getByTestId(`time-control-${PRESET.id}`)).toHaveAttribute('aria-checked', 'true');
        expect(screen.getByTestId('time-control-chosen')).toHaveTextContent(PRESET.label);
    });

    it('a click on an option returns it', () => {
        const props = setup();
        const other = ALL.find((o) => o.id !== PRESET.id && !o.isManual)!;
        fireEvent.click(screen.getByRole('radio', {name: other.label}));
        expect(props.onSelect).toHaveBeenCalledWith(other);
    });

    it('with an assigned game the options are unavailable', () => {
        setup({disabled: true});
        for (const option of screen.getAllByRole('radio')) expect(option).toBeDisabled();
    });

    it('manual mode: fields and clamping of values to 1–240 minutes and 0–180 seconds', () => {
        const props = setup({selectedTimeControl: MANUAL});
        const [base, inc] = screen.getAllByRole('spinbutton');
        expect(base).toHaveValue(7);
        expect(inc).toHaveValue(4);
        fireEvent.change(base, {target: {value: '999'}});
        expect(props.onManualBaseMinutesChange).toHaveBeenLastCalledWith(240);
        fireEvent.change(base, {target: {value: '0'}});
        expect(props.onManualBaseMinutesChange).toHaveBeenLastCalledWith(1);
        fireEvent.change(inc, {target: {value: '500'}});
        expect(props.onManualIncSecondsChange).toHaveBeenLastCalledWith(180);
        fireEvent.change(inc, {target: {value: '-5'}});
        expect(props.onManualIncSecondsChange).toHaveBeenLastCalledWith(0);
    });

    it('a ready-made option has no manual setting fields', () => {
        setup();
        expect(screen.queryAllByRole('spinbutton')).toHaveLength(0);
    });
});
