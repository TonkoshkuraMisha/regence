// --- FILE: frontend/src/components/chessboard/ChallengeDialog.tsx ---
// The terms of a challenge to a chosen player (task 44.14, owner request of 09.12.2026): "Challenge" on a profile used to
// send at once an invitation with whatever control the lobby held (3+2 by default). This window asks first: the time
// control (the same presets as "New game" - the game hall passes its TimeControlPicker), rated or casual, and the
// player's colour. "Send" creates the invitation with these terms (useDirectChallenge.confirmAsk); "Cancel" or Esc sends
// nothing. The choices are the game hall's own state, so the lobby and the invitation panel keep them afterwards.

import type {ReactNode} from 'react';
import {Swords} from 'lucide-react';
import {useI18n} from '../../i18n';
import {displayPlayerName} from '../../config/players';
import {Button, Modal} from '../ui';
import type {ColorPref} from './boardUtils';

const COLORS: readonly ColorPref[] = ['white', 'random', 'black'];
const COLOR_LABEL = {white: 'matchmaking.colorWhite', random: 'matchmaking.colorRandom', black: 'matchmaking.colorBlack'} as const;

export interface ChallengeDialogProps {
    /** The opponent being challenged; null - the window is closed. */
    opponent: string | null;
    /** The time control picker of the game hall. */
    timeControl: ReactNode;
    rated: boolean;
    onRatedChange: (rated: boolean) => void;
    color: ColorPref;
    onColorChange: (color: ColorPref) => void;
    onSend: () => void;
    onCancel: () => void;
}

/** A segmented choice of one value, as the matchmaking panel draws its own (role radiogroup, the chosen one filled). */
function Choice<T>({label, options, value, onChange, testId}: {
    label: string; options: ReadonlyArray<readonly [T, string]>; value: T; onChange: (value: T) => void; testId: string;
}) {
    return (
        <div className="flex flex-wrap items-center justify-between gap-2 text-sm font-bold text-amber-200">
            <span>{label}</span>
            <div role="radiogroup" aria-label={label} data-testid={testId}
                 className="flex items-center gap-1 bg-black/50 p-0.5 rounded border border-amber-900/50">
                {options.map(([option, text]) => (
                    <button key={String(option)} type="button" role="radio" aria-checked={value === option}
                            onClick={() => onChange(option)}
                            className={`px-2.5 py-1 rounded text-xs font-bold transition cursor-pointer ${
                                value === option ? 'bg-amber-700 text-white' : 'text-boxwood/70 hover:text-amber-200'
                            }`}>
                        {text}
                    </button>
                ))}
            </div>
        </div>
    );
}

/** The window "Challenge <name>": control, rated or casual, colour, then "Send". */
export function ChallengeDialog({opponent, timeControl, rated, onRatedChange, color, onColorChange, onSend, onCancel}: ChallengeDialogProps) {
    const {t} = useI18n();
    return (
        <Modal open={opponent !== null} onClose={onCancel} size="lg" icon={<Swords size={18}/>} testId="challenge-dialog"
               title={t('challengeDialog.title', {name: opponent ? displayPlayerName(opponent, t) : ''})}>
            {timeControl}
            <Choice label={t('matchmaking.gameType')} value={rated} onChange={onRatedChange} testId="challenge-rated"
                    options={[[true, t('common.rated')], [false, t('common.casual')]]}/>
            <Choice label={t('challengeDialog.color')} value={color} onChange={onColorChange} testId="challenge-color"
                    options={COLORS.map((c) => [c, t(COLOR_LABEL[c])] as const)}/>
            <div className="flex justify-end gap-2 pt-1">
                <Button variant="secondary" onClick={onCancel}>{t('common.cancel')}</Button>
                <Button variant="primary" onClick={onSend} data-testid="challenge-send" icon={<Swords size={15}/>}>
                    {t('challengeDialog.send')}
                </Button>
            </div>
        </Modal>
    );
}
