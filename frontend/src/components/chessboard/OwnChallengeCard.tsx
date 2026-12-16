// --- FILE: frontend/src/components/chessboard/OwnChallengeCard.tsx ---
// "Your challenge" card in the game hall (owner's remark of 02.12: after challenging, the player did not see their own
// challenge). While a lobby challenge waits for an opponent, or a direct challenge from a profile waits for the friend's
// answer, the left column shows what the others see: the player's name and rating, to whom (the open lobby or the named
// player), the time control with its category, rated or casual, and how long it has been waiting. Both can be
// cancelled here (a direct challenge since the owner's report of 11.12.2026: cancelling withdraws its invitation). The
// values come from the server's lobby entry of the player when it is there (GET /profile/matchmaking/queue, the same
// row other players get), otherwise from what the client has just sent.
// When nobody takes an open lobby challenge for BOT_OFFER_AFTER_MS, the card offers a bot instead (task 41.14, owner
// decision P7 - only an offer: the button withdraws the challenge and opens the choice of opponent).
// Texts: the newGame.* and common.* catalog keys.

import {useEffect, useState} from 'react';
import {Bot, Clock, Swords} from 'lucide-react';
import {timeControlCategory, timeControlLabel} from '../../config/timeControls';
import {useI18n} from '../../i18n';
import {Button} from '../ui';
import {everyWhileVisible} from '../../hooks/useTick';

// How often the waiting time is redrawn, ms.
const TICK_MS = 1000;
/** How long an open lobby challenge waits before the card offers a bot (owner decision P7). */
export const BOT_OFFER_AFTER_MS = 30_000;

export interface OwnChallenge {
    /** The opponent of a direct challenge; null - an open challenge in the lobby. */
    target: string | null;
    baseMs: number;
    incrementMs: number;
    rated: boolean;
    /** When the challenge was made (Date.now()), for the waiting time. */
    since: number;
    /** The invitation code of a direct challenge: cancelling withdraws exactly this one. */
    code?: string;
}

interface Props {
    challenge: OwnChallenge;
    username: string;
    /** The rating the lobby shows next to the name (the server's lobby entry); null - not known yet. */
    rating: number | null;
    /** Cancels the challenge (a lobby one, or withdraws a direct one); without it the card has no cancel button. */
    onCancel?: () => void;
    /** Withdraws the challenge and opens the choice of a bot; without it no bot is offered. */
    onPlayBot?: () => void;
}

/** Waiting time as m:ss. */
function waited(ms: number): string {
    const seconds = Math.max(0, Math.floor(ms / 1000));
    return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
}

export function OwnChallengeCard({challenge, username, rating, onCancel, onPlayBot}: Props) {
    const {t} = useI18n();
    const [now, setNow] = useState(() => Date.now());
    useEffect(() => {
        return everyWhileVisible(() => setNow(Date.now()), TICK_MS);   // the waiting time to look at (task 48.18)
    }, []);

    const minutes = challenge.baseMs / 60000;
    const seconds = challenge.incrementMs / 1000;
    const category = timeControlCategory(challenge.baseMs, challenge.incrementMs);
    return (
        <div role="status" data-testid="own-challenge"
             className="rounded-md bg-emerald-950/70 border border-emerald-600/50 px-3 py-2 text-sm text-emerald-100 flex flex-col gap-1 shrink-0">
            <div className="flex items-center justify-between gap-2">
                <span className="font-bold flex items-center gap-1.5"><Swords size={14}/> {t('newGame.ownChallenge')}</span>
                <span className="font-mono text-xs flex items-center gap-1 animate-pulse" data-testid="own-challenge-waited">
                    <Clock size={12}/> {waited(now - challenge.since)}
                </span>
            </div>
            <div data-testid="own-challenge-who">
                <span className="font-bold text-amber-200">{username}</span>
                {rating !== null && <span className="font-mono text-amber-300/90"> ({rating})</span>}
                {' '}{challenge.target ? t('newGame.ownChallengeTo', {name: challenge.target}) : t('newGame.ownChallengeLobby')}
            </div>
            {/* The terms and Cancel share a row (owner bug report 16.12.2026: the hall column needs the height). */}
            <div className="flex items-center justify-between gap-2">
                <div className="text-xs text-emerald-100/85" data-testid="own-challenge-terms">
                    {timeControlLabel(minutes, seconds)} · {t(`ratingCategory.${category}`)} · {t(challenge.rated ? 'common.rated' : 'common.casual')}
                </div>
                {onCancel && <Button size="sm" className="shrink-0" onClick={onCancel} data-testid="own-challenge-cancel">{t('common.cancel')}</Button>}
            </div>
            {onPlayBot && !challenge.target && now - challenge.since >= BOT_OFFER_AFTER_MS && (
                <div className="flex flex-col gap-1 border-t border-emerald-600/30 pt-1.5" data-testid="own-challenge-bot-offer">
                    <span className="text-xs">{t('newGame.botOffer')}</span>
                    <Button size="sm" className="self-start" icon={<Bot size={14}/>} onClick={onPlayBot}
                            data-testid="own-challenge-play-bot">{t('newGame.botOfferPlay')}</Button>
                </div>
            )}
        </div>
    );
}
