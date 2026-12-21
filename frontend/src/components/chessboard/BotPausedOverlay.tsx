// --- FILE: frontend/src/components/chessboard/BotPausedOverlay.tsx ---
// The cover over the board while a casual bot game is paused (task 48.13, step 54, from Chessboard.tsx): it hides the
// position, says the game is paused and offers "Resume". Only the board shows it - the pause itself (who may pause, the
// stopped clock and bot) is the board's state (Chessboard.tsx, botPaused / canPauseBot). Texts: controls.pausedTitle,
// controls.pausedHint, controls.resume.

import {useI18n} from '../../i18n';

export function BotPausedOverlay({onResume}: {onResume: () => void}) {
    const {t} = useI18n();
    return (
        <div className="absolute inset-0 z-40 rounded-lg bg-black/85 flex flex-col items-center justify-center gap-3 text-center p-4"
             data-testid="bot-paused-overlay">
            <span className="text-xl font-bold text-amber-200">{t('controls.pausedTitle')}</span>
            <span className="text-sm text-boxwood/80">{t('controls.pausedHint')}</span>
            <button type="button" onClick={onResume} data-testid="bot-resume"
                    className="px-4 py-2 rounded bg-emerald-700 hover:bg-emerald-600 text-white font-bold cursor-pointer">
                {t('controls.resume')}
            </button>
        </div>
    );
}
