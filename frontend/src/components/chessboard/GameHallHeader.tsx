// --- FILE: frontend/src/components/chessboard/GameHallHeader.tsx ---
// Header of the main board's left column: section name, current session score, sound and board flip. The session
// score is computed by Chessboard from the results of games against humans and bots played since the page was opened; it is
// never saved, resets on reload and is shown only after the first finished game (a row of zeros said nothing, 29.11).
// A muted sound is remembered by services/soundEngine.ts (localStorage). Sound and flip are icon buttons with tooltips.
// The section name carries the "Play" glyph of the menu (owner remark 01.12: titles without a glyph read as plain text).

import {RefreshCw, Volume2, VolumeX} from 'lucide-react';
import {useI18n} from '../../i18n';
import {Glyph} from '../ui';
import type {SessionScore} from './hooks/useSessionScore';

export interface GameHallHeaderProps {
    sessionStats: SessionScore;
    isSoundMuted: boolean;
    onToggleSound: () => void;
    onFlipBoard: () => void;
}

const ICON_BUTTON = 'p-1.5 rounded-md transition cursor-pointer';

/** Left column header: section name, current session score, sound and board flip. */
export function GameHallHeader({sessionStats, isSoundMuted, onToggleSound, onFlipBoard}: GameHallHeaderProps) {
    const {t} = useI18n();
    const played = sessionStats.wins + sessionStats.losses + sessionStats.draws > 0;
    return (
        <div className="flex justify-between items-center shrink-0 px-1">
            <div className="flex items-baseline gap-2 min-w-0">
                <div className="text-sm text-boxwood/85 font-semibold flex items-center gap-1.5">
                    <Glyph name="knight" size={18}/>{t('hall.title')}
                </div>
                {played && (
                    <div className="text-xs font-bold flex items-center gap-1.5 font-mono" data-testid="session-score">
                        <span className="text-boxwood/70 font-sans font-normal">{t('hall.sessionScore')}</span>
                        <span className="text-emerald-400">+{sessionStats.wins}</span>
                        <span className="text-red-400">-{sessionStats.losses}</span>
                        <span className="text-gray-300">={sessionStats.draws}</span>
                    </div>
                )}
            </div>

            <div className="flex items-center gap-0.5">
                <button
                    type="button"
                    onClick={onToggleSound}
                    className={`${ICON_BUTTON} ${isSoundMuted ? 'text-red-300 hover:bg-red-950/50' : 'text-boxwood/80 hover:text-amber-200 hover:bg-black/30'}`}
                    title={t(isSoundMuted ? 'common.soundOn' : 'common.soundOff')}
                    aria-label={t(isSoundMuted ? 'common.soundOn' : 'common.soundOff')}
                >
                    {isSoundMuted ? <VolumeX size={16}/> : <Volume2 size={16}/>}
                </button>
                <button
                    type="button"
                    onClick={onFlipBoard}
                    className={`${ICON_BUTTON} text-boxwood/80 hover:text-amber-200 hover:bg-black/30`}
                    title={t('common.flipBoard')}
                    aria-label={t('common.flipBoard')}
                >
                    <RefreshCw size={16}/>
                </button>
            </div>
        </div>
    );
}
