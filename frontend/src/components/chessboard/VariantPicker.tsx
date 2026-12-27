// --- FILE: frontend/src/components/chessboard/VariantPicker.tsx ---
// The game variant picker - standard chess or Chess960 (Fischer random) - shared by the invitation of a friend
// (MatchmakingPanel) and the bot game (HistoricalBotsPanel, task 48.35): one control, one set of labels
// (matchmaking.variant, matchmaking.variants.*). The note under a Fischer choice says what changes: a random setup, no
// odds and no rating.

import {useI18n} from '../../i18n';

export type GameVariant = 'standard' | 'chess960';

interface VariantPickerProps {
    value: GameVariant;
    onChange: (variant: GameVariant) => void;
    /** The test id of the label; the select gets `${testId}-select`. */
    testId: string;
}

export function VariantPicker({value, onChange, testId}: VariantPickerProps) {
    const {t} = useI18n();
    return (
        <label className="flex flex-wrap items-center gap-1.5 text-xs text-amber-200" data-testid={testId}>
            {t('matchmaking.variant')}
            <select value={value} data-testid={`${testId}-select`}
                    onChange={(e) => onChange(e.target.value as GameVariant)}
                    className="bg-black/40 rounded px-1 py-0.5">
                <option value="standard">{t('matchmaking.variants.standard')}</option>
                <option value="chess960">{t('matchmaking.variants.chess960')}</option>
            </select>
            {value === 'chess960' && <span className="w-full text-boxwood/70">{t('matchmaking.variants.chess960Note')}</span>}
        </label>
    );
}
