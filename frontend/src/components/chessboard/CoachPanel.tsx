// --- FILE: frontend/src/components/chessboard/CoachPanel.tsx ---
// Panel for playing with the coach (tasks 11.3, 11.4): enabling, level, a stepped hint, a bad-move warning
// ("Why?", "Switch", "Keep", "Disagree"), a text explanation and the auxiliary board. Markup
// only: state and server requests are in the useCoachMode hook (passed whole as the coach prop), the explanation
// text is assembled from the coach.* catalog keys (services/coach.ts). Chessboard shows the panel on the free
// board and in a game against a bot; in a game against a human and for a spectator it is absent.

import type {ReactNode} from 'react';
import {GraduationCap} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import {coachText} from '../../services/coach';
import {COACH_LEVELS} from './hooks/useCoachMode';
import type {CoachLevel, UseCoachModeResult} from './hooks/useCoachMode';

interface Props {
    coach: UseCoachModeResult;
    /** A ladder or tournament game is in progress: the coach is unavailable (the game would not be counted). */
    locked: boolean;
    /** A bot game is in progress (not finished): show the "training" mark. */
    inBotGame: boolean;
    /** A hint can be requested: live position, the player's turn, game not over and no move check running. */
    canAdvise: boolean;
    onAdvice: () => void;
    onTakeBack: () => void;
    /** The auxiliary board is open: shown under the panel (children). */
    auxOpen?: boolean;
    onToggleAux?: () => void;
    children?: ReactNode;
}

// The hint button label names the next step: the index is the number of steps already shown (hintStep).
const HINT_BUTTON_KEYS = ['coachMode.advice', 'coachMode.hintPiece', 'coachMode.hintMove'] as const;

// Move classification from the server (the classification field of the /analysis/check-move response) -> warning heading;
// for another classification, the generic coachMode.verdictMissed heading.
const VERDICT_KEYS: Record<string, 'coachMode.verdictBlunder' | 'coachMode.verdictMistake' | 'coachMode.verdictInaccuracy'> = {
    Blunder: 'coachMode.verdictBlunder',
    Mistake: 'coachMode.verdictMistake',
    Inaccuracy: 'coachMode.verdictInaccuracy',
};

/** Coach panel under the move list; children is the auxiliary board, visible when auxOpen. */
export function CoachPanel({
    coach, locked, inBotGame, canAdvise, onAdvice, onTakeBack, auxOpen = false, onToggleAux, children,
}: Props) {
    const {t} = useI18n();
    const warning = coach.pending?.status === 'warning' ? coach.pending.check : undefined;
    // The explanation of a bad move ("Why?") outranks the hint: it is shown while it exists.
    const shownText = coachText(coach.explanation ?? coach.advice, t);

    return (
        <section aria-label={t('coachMode.title')} data-testid="coach-panel"
                 className="bg-acacia-dark p-2.5 rounded-md border border-amber-700/40 text-xs text-boxwood-light flex flex-col gap-2">
            <div className="flex items-center justify-between gap-2">
                <label className="flex items-center gap-1.5 font-bold text-amber-400 cursor-pointer">
                    <GraduationCap size={14}/>
                    <input type="checkbox" className="accent-amber-600" data-testid="coach-toggle"
                           checked={coach.enabled && !locked} disabled={locked}
                           onChange={(e) => coach.setEnabled(e.target.checked)}/>
                    {t('coachMode.title')}
                </label>
                {coach.enabled && !locked && (
                    <select aria-label={t('coachMode.levelLabel')} value={coach.level} data-testid="coach-level"
                            onChange={(e) => coach.setLevel(e.target.value as CoachLevel)}
                            className="bg-black/40 border border-amber-900/50 rounded px-1 py-0.5 text-boxwood-light">
                        {COACH_LEVELS.map((level) => (
                            <option key={level} value={level}>{t(`coachMode.levels.${level}`)}</option>
                        ))}
                    </select>
                )}
            </div>

            {locked && <p className="text-boxwood/70">{t('coachMode.lockedLadder')}</p>}
            {!locked && !coach.enabled && <p className="text-boxwood/70">{t('coachMode.hint')}</p>}

            {coach.enabled && !locked && (
                <>
                    <div className="flex items-center justify-between gap-2">
                        <button type="button" onClick={onAdvice}
                                disabled={!canAdvise || coach.adviceLoading || coach.hintFinal}
                                data-testid="coach-advice"
                                className="px-2 py-1 rounded bg-amber-800 hover:bg-amber-700 text-white font-bold disabled:opacity-40 cursor-pointer disabled:cursor-not-allowed">
                            {coach.adviceLoading
                                ? t('coachMode.thinking')
                                : t(HINT_BUTTON_KEYS[Math.min(coach.hintStep, HINT_BUTTON_KEYS.length - 1)])}
                        </button>
                        {onToggleAux && (
                            <button type="button" onClick={onToggleAux} data-testid="aux-toggle" aria-pressed={auxOpen}
                                    className="px-2 py-1 rounded bg-black/40 border border-amber-900/50 hover:border-amber-500 cursor-pointer">
                                {t('coachMode.auxOpen')}
                            </button>
                        )}
                        <span className="text-boxwood/70" data-testid="coach-hints-used">
                            {t('coachMode.hintsUsed', {count: coach.hintsUsed})}
                        </span>
                    </div>
                    {inBotGame && coach.assisted && (
                        <p className="text-amber-300/80" data-testid="coach-assisted">{t('coachMode.assistedGame')}</p>
                    )}
                    {/* The line keeps its place while no move is being checked, so the panel does not jump on
                        every move. */}
                    <p data-testid="coach-checking" aria-hidden={coach.pending?.status !== 'checking'}
                       className={coach.pending?.status === 'checking' ? 'animate-pulse text-amber-300' : 'invisible'}>
                        {t('coachMode.checking')}
                    </p>
                </>
            )}

            {warning && (
                <div role="alert" data-testid="coach-warning"
                     className="p-2 rounded bg-rose-950/60 border border-rose-500/50 flex flex-col gap-1.5">
                    <p className="font-bold text-rose-200">
                        {warning.classification && VERDICT_KEYS[warning.classification]
                            ? t(VERDICT_KEYS[warning.classification])
                            : t('coachMode.verdictMissed')}
                        {warning.missed_tactic && warning.classification !== 'Blunder' && ` ${t('coachMode.missedTactic')}`}
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                        <button type="button" onClick={coach.showWhy} data-testid="coach-why"
                                className="px-2 py-0.5 rounded bg-black/40 border border-amber-700/50 hover:border-amber-500 cursor-pointer">
                            {t('coachMode.why')}
                        </button>
                        <button type="button" onClick={onTakeBack} data-testid="coach-takeback"
                                className="px-2 py-0.5 rounded bg-amber-800 hover:bg-amber-700 text-white font-bold cursor-pointer">
                            {t('coachMode.takeBack')}
                        </button>
                        <button type="button" onClick={coach.keepMove} data-testid="coach-keep"
                                className="px-2 py-0.5 rounded bg-black/40 border border-amber-700/50 hover:border-amber-500 cursor-pointer">
                            {t('coachMode.keep')}
                        </button>
                        <button type="button" onClick={coach.dispute} data-testid="coach-dispute"
                                title={t('coachMode.disagreeHint')}
                                className="px-2 py-0.5 rounded bg-black/40 border border-amber-700/50 hover:border-amber-500 cursor-pointer">
                            {t('coachMode.disagree')}
                        </button>
                    </div>
                </div>
            )}

            {shownText && (
                <p className="leading-snug" data-testid="coach-text">{shownText}</p>
            )}
            {(coach.explanation || coach.advice) && (
                <p className="text-[11px] text-boxwood/60">{t('coachMode.legend')}</p>
            )}
            {coach.disputeSent && (
                <p className="text-amber-200/80" role="status" data-testid="coach-dispute-sent">{t('coachMode.disputeSent')}</p>
            )}
            {coach.error && <p className="text-rose-300" role="status">{renderUiMessage(coach.error, t)}</p>}
            {auxOpen && children}
        </section>
    );
}
