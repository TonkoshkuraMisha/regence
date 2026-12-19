// --- FILE: frontend/src/components/chessboard/OpponentGonePanel.tsx ---
// The opponent left one's own live game (task 41.4, owner decision P6): a countdown until a claim opens (30 s in bullet
// and blitz, 60 s in rapid and classical - the server sends claim_after_ms in opponent_disconnected), then the buttons
// "Claim the win" / "Call it a draw" and the time left until the automatic win. The data comes from useGameSocket
// (opponentGone); the server rechecks the claim (claim_abandoned, refusal claim_too_early). Rendered by Chessboard.tsx.
// The countdown runs on performance.now(), like opponentGone.since: the device clock does not move it (task 39.100).

import {useEffect, useState} from 'react';
import {UserX} from 'lucide-react';
import {useI18n} from '../../i18n';
import type {OpponentGone} from './hooks/useGameSocket';
import {everyWhileVisible} from '../../hooks/useTick';

/** How often the countdown is redrawn, ms. */
const TICK_MS = 500;
/** After a claim the buttons rest this long; if the game is still on (a refusal, claim_too_early), they come back. */
const CLAIM_RETRY_MS = 3000;

export function OpponentGonePanel({gone, onClaim}: { gone: OpponentGone; onClaim: (claim: 'win' | 'draw') => void }) {
    const {t} = useI18n();
    const [now, setNow] = useState(() => performance.now());
    const [sent, setSent] = useState(false);

    useEffect(() => {
        setSent(false);
        return everyWhileVisible(() => setNow(performance.now()), TICK_MS);   // a countdown to look at (task 48.18)
    }, [gone]);

    const away = now - gone.since;
    const claimable = away >= gone.claimAfterMs;
    const seconds = (ms: number) => Math.max(0, Math.ceil(ms / 1000));
    const claim = (choice: 'win' | 'draw') => {
        setSent(true);
        onClaim(choice);
        window.setTimeout(() => setSent(false), CLAIM_RETRY_MS);
    };

    return (
        <div role="status" data-testid="opponent-gone"
             className="bg-amber-950/90 p-2 rounded-md border border-amber-600/50 text-xs text-amber-200 text-center flex flex-col gap-1.5 shrink-0">
            <span className="flex items-center justify-center gap-1.5">
                <UserX size={14} aria-hidden="true"/>
                {claimable
                    ? t('opponentGone.claimable', {seconds: seconds(gone.maxWaitMs - away)})
                    : t('opponentGone.waiting', {seconds: seconds(gone.claimAfterMs - away)})}
            </span>
            {claimable && (
                <div className="flex justify-center gap-2">
                    <button type="button" onClick={() => claim('win')} disabled={sent} data-testid="claim-win"
                            className="px-3 py-1 bg-emerald-800 hover:bg-emerald-700 text-white rounded text-xs font-bold cursor-pointer disabled:opacity-40">
                        {t('opponentGone.win')}
                    </button>
                    <button type="button" onClick={() => claim('draw')} disabled={sent} data-testid="claim-draw"
                            className="px-3 py-1 bg-slate-700 hover:bg-slate-600 text-white rounded text-xs font-bold cursor-pointer disabled:opacity-40">
                        {t('opponentGone.draw')}
                    </button>
                </div>
            )}
        </div>
    );
}
