// --- FILE: frontend/src/components/chessboard/BotsChooser.tsx ---
// The "Bot" step of the New game window (task 48.13, step 15: taken out of Chessboard.tsx, behaviour unchanged): three
// tabs - historical masters, the opponent workshop and the club ladder - and the panel of the chosen one. The ladder keeps
// its progress on the server, so a guest gets no ladder tab. The chosen tab is held by the caller: the window mounts this
// step only while it is shown, and the player's tab must survive going back a step.

import type {ReactNode} from 'react';
import {useI18n} from '../../i18n';

/** The tabs of the bot step. */
export const BOT_VIEWS = ['historical', 'workshop', 'ladder'] as const;
export type BotsView = (typeof BOT_VIEWS)[number];

const VIEW_LABEL = {historical: 'hall.viewHistorical', workshop: 'hall.viewWorkshop', ladder: 'hall.viewLadder'} as const;

interface Props {
    view: BotsView;
    onViewChange: (view: BotsView) => void;
    /** A guest: no ladder tab. */
    guest: boolean;
    historical: ReactNode;
    workshop: ReactNode;
    ladder: ReactNode;
}

export function BotsChooser({view, onViewChange, guest, historical, workshop, ladder}: Props) {
    const {t} = useI18n();
    const views = guest ? BOT_VIEWS.filter((option) => option !== 'ladder') : BOT_VIEWS;
    // A tab this player does not have (a session that ended on the ladder tab) shows the masters, not an empty panel with
    // no tab selected (task 39.94).
    const shown: BotsView = (views as readonly BotsView[]).includes(view) ? view : 'historical';
    return (
        <div className="flex-1 min-h-0 flex flex-col gap-1.5">
            <div className={`grid ${guest ? 'grid-cols-2' : 'grid-cols-3'} gap-1 text-xs font-bold`} role="tablist">
                {views.map((option) => (
                    <button key={option} type="button" role="tab" aria-selected={shown === option}
                            onClick={() => onViewChange(option)}
                            className={`py-1 rounded border cursor-pointer ${shown === option
                                ? 'bg-amber-800 text-white border-amber-400'
                                : 'bg-black/35 text-boxwood/85 border-amber-900/40 hover:border-amber-600/50'}`}>
                        {t(VIEW_LABEL[option])}
                    </button>
                ))}
            </div>
            {shown !== 'historical' ? (
                <div className="flex-1 min-h-0 bg-acacia-dark p-2.5 rounded-md border border-amber-700/40 overflow-y-auto flex flex-col gap-2">
                    {shown === 'ladder' ? ladder : workshop}
                </div>
            ) : historical}
        </div>
    );
}
