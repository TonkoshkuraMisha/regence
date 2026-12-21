// --- FILE: frontend/src/components/chessboard/hooks/useInviteLink.ts ---
// The player's own invitation link (task 48.13, step 82, from useGameSocket.ts): its code, the "link copied" mark and
// the actions - create it over the socket (create_invite with the chosen control, colour, rating choice and odds or
// Chess960), copy it, withdraw it (POST /profile/matchmaking/invite/{code}/cancel; there is no socket action for that).
// The code arrives with the server's invite_created event, which useGameSocket handles (setCreatedInviteCode and
// copyInviteLink); a new game or another rating choice drops it.

import {useCallback, useEffect, useState} from 'react';
import {gameSocket} from '../../../services/gameSocket';
import {apiResponse} from '../../../services/http';
import {challengeLink} from '../../../services/social';
import {quietFailure, showFailure} from '../../../services/failures';
import {controlFields} from '../../../config/timeControls';
import {inviteOddsFields} from '../odds';
import type {OddsChoice} from '../odds';
import type {ColorPref} from '../boardUtils';
import {useLater} from './useLater';

/** How long "link copied" stays after the copy button (a repeat the player asked for; the first copy is the caller's). */
const RECOPY_SHOW_MS = 2500;

export interface InviteTerms {
    baseMinutes: number;
    incSeconds: number;
    colorPref: ColorPref;
    rated: boolean;
    odds?: OddsChoice;
    variant: 'standard' | 'chess960';
}

export function useInviteLink({baseMinutes, incSeconds, colorPref, rated, odds, variant}: InviteTerms) {
    const [createdInviteCode, setCreatedInviteCode] = useState<string | null>(null);
    const [inviteCopied, setInviteCopied] = useState(false);
    // The "copied" mark's timer dies with the board (task 42.20).
    const later = useLater();

    // An invitation link is created for a specific game type: after the type changes it is no longer the right one.
    useEffect(() => {
        setCreatedInviteCode(null);
    }, [rated]);

    // Copies the invitation link to the clipboard (when the browser allows) and shows "link copied" for showMs: on the
    // server's create answer and on the copy button (step 77: one rule instead of two copies).
    const copyInviteLink = useCallback((code: string, showMs: number) => {
        const url = challengeLink(code, window.location.origin);
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(url).catch(showFailure('common.copyFailed'));
        }
        setInviteCopied(true);
        later(() => setInviteCopied(false), showMs);
    }, [later]);

    const handleCreatePrivateInvite = useCallback(() => {
        gameSocket.send('create_invite', {
            ...controlFields(baseMinutes, incSeconds),
            color_pref: colorPref,
            rated,
            ...(variant === 'chess960' ? {variant: 'chess960'} : (odds ? inviteOddsFields(odds) : {})),
        });
    }, [baseMinutes, incSeconds, colorPref, rated, odds, variant]);

    const handleCopyInviteLink = useCallback(() => {
        if (!createdInviteCode) return;
        copyInviteLink(createdInviteCode, RECOPY_SHOW_MS);
    }, [createdInviteCode, copyInviteLink]);

    const cancelPrivateInvite = useCallback((code?: string | null) => {
        const withdrawn = code ?? createdInviteCode;
        if (!withdrawn) return;
        if (withdrawn === createdInviteCode) setCreatedInviteCode(null);
        apiResponse(`/profile/matchmaking/invite/${encodeURIComponent(withdrawn)}/cancel`, {method: 'POST'})
            .catch(quietFailure('withdraw the invitation'));
    }, [createdInviteCode]);

    return {
        createdInviteCode, setCreatedInviteCode, inviteCopied, copyInviteLink,
        handleCreatePrivateInvite, handleCopyInviteLink, cancelPrivateInvite,
    };
}
