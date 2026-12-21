// --- FILE: frontend/src/components/chessboard/BotOpponentNote.tsx ---
// The note of the bot the player faces (task 48.13, step 55, from Chessboard.tsx): "<name> thinks", a pulsing
// "thinking..." while the bot looks for a move, and its latest remark - or, before it said anything, its motto. The
// remark is a status code the catalogs turn into text (status.ts, botComments.*); the name and motto come from the bot's
// profile (useBotGame / botProfileFor).

import {useI18n} from '../../i18n';
import {renderStatus} from './status';
import type {GameStatus} from './status';

export interface BotOpponentNoteProps {
    shortName: string;
    motto: string;
    thinking: boolean;
    comment: GameStatus | null;
}

export function BotOpponentNote({shortName, motto, thinking, comment}: BotOpponentNoteProps) {
    const {t} = useI18n();
    return (
        <div className="p-2 rounded-md bg-black/55 border border-amber-600/40 text-xs text-amber-100 shrink-0" data-testid="opponent-note">
            <div className="font-bold text-amber-400 mb-0.5 flex justify-between">
                <span>{t('bots.thought', {name: shortName})}</span>
                {thinking && <span className="animate-pulse text-amber-300 font-mono text-[12px]">{t('bots.thinking')}</span>}
            </div>
            <div className="text-boxwood-light leading-snug">{comment ? renderStatus(comment, t) : motto}</div>
        </div>
    );
}
