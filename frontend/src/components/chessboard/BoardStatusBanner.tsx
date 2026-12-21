// --- FILE: frontend/src/components/chessboard/BoardStatusBanner.tsx ---
// The status line under the board's tabs (task 48.13, step 56, from Chessboard.tsx): the game's end, a refusal, a
// connection note - any status the board shows - and, when it is the opponent's draw offer, "Accept" and "Decline", with
// a warning when an arena draw this early scores nothing (earlyDrawMoves: the moves still needed; null - no warning).
// The status is a code the catalogs turn into text (status.ts); the board keeps it mounted inside an assertive live
// region, so a screen reader speaks it at once (task 36.9).

import {useI18n} from '../../i18n';
import {hasStatusKey, renderStatus} from './status';
import type {GameStatus} from './status';

export interface BoardStatusBannerProps {
    status: GameStatus;
    /** Moves before an arena draw scores; null when the draw would score as usual. */
    earlyDrawMoves: number | null;
    onAcceptDraw: () => void;
    onDeclineDraw: () => void;
}

export function BoardStatusBanner({status, earlyDrawMoves, onAcceptDraw, onDeclineDraw}: BoardStatusBannerProps) {
    const {t} = useI18n();
    const drawOffered = hasStatusKey(status, 'status.drawOffered');
    return (
        <div
            className="bg-amber-950/90 p-2 rounded-md border border-amber-600/50 text-xs text-amber-200 text-center flex flex-col gap-1.5 shrink-0">
            <span>{renderStatus(status, t)}</span>
            {drawOffered && earlyDrawMoves !== null && (
                <span className="text-amber-300/90" data-testid="early-draw-warning-offer">
                    {t('controls.earlyArenaDraw', {moves: earlyDrawMoves})}
                </span>
            )}
            {drawOffered && (
                <div className="flex justify-center gap-2">
                    <button
                        onClick={onAcceptDraw}
                        className="px-3 py-1 bg-emerald-800 hover:bg-emerald-700 text-white rounded text-xs font-bold cursor-pointer"
                    >
                        {t('common.accept')}
                    </button>
                    <button
                        onClick={onDeclineDraw}
                        className="px-3 py-1 bg-red-800 hover:bg-red-700 text-white rounded text-xs font-bold cursor-pointer"
                    >
                        {t('common.decline')}
                    </button>
                </div>
            )}
        </div>
    );
}
