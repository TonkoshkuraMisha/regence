// --- FILE: frontend/src/components/chessboard/TimeControlPicker.tsx ---
// Time control choice: ready-made options by category (bullet, blitz, rapid, classical) and manual setting of minutes and
// increment. The options are in config/timeControls.ts. The chosen control applies to a lobby challenge, to an invitation
// link and to a bot game; Chessboard keeps it in memory (after a reload, the default control).
// All options are shown at once as a grid - a row per category, a compact "3+2" button per option - so the "New game"
// window never needs a scroll or a drop-down list (owner's remark of 02.12: windows show everything at once). The full
// name and the description of the chosen option are written under the grid; the heading is the caller's (the window's
// step line), the grid keeps the name only for screen readers.
// Manual setting: 1-240 minutes and 0-180 seconds of increment.

import {Sliders} from 'lucide-react';
import {TIME_CONTROLS} from '../../config/timeControls';
import type {TimeControlOption} from '../../config/timeControls';
import {useI18n} from '../../i18n';

export interface TimeControlPickerProps {
    selectedTimeControl: TimeControlOption;
    manualBaseMinutes: number;
    manualIncSeconds: number;
    onManualBaseMinutesChange: (minutes: number) => void;
    onManualIncSecondsChange: (seconds: number) => void;
    onSelect: (option: TimeControlOption) => void;
    /** While a game is already assigned/in progress, the time control cannot be changed. */
    disabled: boolean;
}

/** Time control choice: a grid of presets by category + manual setting of minutes/bonus. */
export function TimeControlPicker({
    selectedTimeControl, manualBaseMinutes, manualIncSeconds, onManualBaseMinutesChange,
    onManualIncSecondsChange, onSelect, disabled,
}: TimeControlPickerProps) {
    const {t} = useI18n();
    return (
        <>
            <div className="flex flex-col gap-1.5" role="radiogroup" aria-label={t('timeControl.title')}
                 data-testid="time-control-grid">
                {TIME_CONTROLS.map((group) => (
                    <div key={group.category} className="grid grid-cols-[5.5rem_1fr] items-center gap-2">
                        <span className="text-xs uppercase tracking-wider text-amber-400 font-bold">{group.title}</span>
                        <div className="flex flex-wrap gap-1.5">
                            {group.options.map((opt) => {
                                const isSelected = selectedTimeControl.id === opt.id;
                                return (
                                    <button
                                        key={opt.id}
                                        type="button"
                                        role="radio"
                                        aria-checked={isSelected}
                                        aria-label={opt.label}
                                        title={`${opt.label} - ${opt.details}`}
                                        disabled={disabled}
                                        data-testid={`time-control-${opt.id}`}
                                        onClick={() => onSelect(opt)}
                                        className={`min-w-[3.25rem] px-2.5 py-1 rounded-md border text-sm font-bold font-mono transition cursor-pointer disabled:cursor-default disabled:opacity-50 ${
                                            isSelected
                                                ? 'bg-amber-700 text-white border-amber-500'
                                                : 'bg-black/40 text-amber-100/90 border-amber-900/60 hover:border-amber-600 hover:text-amber-200'
                                        }`}
                                    >
                                        {opt.isManual ? t('timeControl.custom') : `${opt.base}+${opt.inc}`}
                                    </button>
                                );
                            })}
                        </div>
                    </div>
                ))}
            </div>

            <p className="text-xs text-boxwood/75 leading-snug" data-testid="time-control-chosen">
                <span className="font-bold text-amber-200">
                    {selectedTimeControl.label}
                    {selectedTimeControl.isManual ? t('timeControl.manualSummary', {base: manualBaseMinutes, inc: manualIncSeconds}) : ''}
                </span>
                {' - '}{selectedTimeControl.details}
            </p>

            {selectedTimeControl.isManual && (
                <div className="p-2 rounded bg-black/40 border border-amber-700/40 flex flex-col gap-1.5 text-xs">
                    <div className="text-[12px] uppercase tracking-wider text-amber-400 font-bold flex items-center gap-1.5">
                        <Sliders size={12}/> {t('timeControl.manualTitle')}
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                        <label className="flex flex-col gap-0.5 text-xs text-boxwood/85">
                            <span>{t('timeControl.baseMinutes')}</span>
                            <input
                                type="number"
                                min={1}
                                max={240}
                                value={manualBaseMinutes}
                                disabled={disabled}
                                onChange={(e) => onManualBaseMinutesChange(Math.max(1, Math.min(240, Number(e.target.value) || 1)))}
                                className="bg-black/60 border border-amber-700/50 rounded px-2 py-1 text-amber-200 font-mono text-xs outline-none"
                            />
                        </label>
                        <label className="flex flex-col gap-0.5 text-xs text-boxwood/85">
                            <span>{t('timeControl.increment')}</span>
                            <input
                                type="number"
                                min={0}
                                max={180}
                                value={manualIncSeconds}
                                disabled={disabled}
                                onChange={(e) => onManualIncSecondsChange(Math.max(0, Math.min(180, Number(e.target.value) || 0)))}
                                className="bg-black/60 border border-amber-700/50 rounded px-2 py-1 text-amber-200 font-mono text-xs outline-none"
                            />
                        </label>
                    </div>
                </div>
            )}
        </>
    );
}
