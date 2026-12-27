// A direct challenge from a player's profile (task 17.1; task 48.13, step 21). The profile sends the opponent as a route
// intent; a board without a game first asks the terms (task 44.14: the window ChallengeDialog - control, rated or casual,
// colour; `asking` names the opponent until "Send" or "Cancel"), then creates a private invitation with them and, once
// the server has created it, sends it to that opponent (socialApi.challenge). The card "Your challenge" then shows the terms the invitation was created with - the
// ones the opponent is offered. A withdrawn invitation never brings its card back, even when the challenge was still on
// its way to the server. The invitation itself (create, cancel, its code) is useGameSocket's; this hook only links it to
// the opponent and keeps the card.

import {useCallback, useEffect, useRef, useState} from 'react';
import type {OwnChallenge} from '../OwnChallengeCard';
import {NOT_NOW, useRouteIntent} from './useRouteIntent';

/** The terms of the board's next game, shown on the card. */
export interface ChallengeTerms {
    baseMs: number;
    incrementMs: number;
    rated: boolean;
}

export interface DirectChallengeOptions {
    /** The opponent the profile page sent, if any. */
    target: string | null | undefined;
    /** No game on the board: only then is the intent taken. */
    boardFree: boolean;
    /** Asks the server for a private invitation (its code arrives as inviteCode). */
    createInvite: () => void;
    inviteCode: string | null;
    terms: ChallengeTerms;
    /** Sends the invitation to the opponent. */
    send: (target: string, code: string) => Promise<unknown>;
    /** Cancels an invitation - the one given, or the board's current one. */
    cancelInvite: (code?: string | null) => void;
    /** Clears the route intent, so it is taken once. */
    takeIntent: () => void;
    onFailure: (error: unknown) => void;
}

export interface DirectChallenge {
    /** The opponent whose challenge terms are being chosen (the window is open); null - none. */
    asking: string | null;
    /** "Send" in the window: creates the invitation with the terms chosen there (nothing when a game began meanwhile). */
    confirmAsk: () => void;
    /** "Cancel" in the window: no invitation, no challenge. */
    dismissAsk: () => void;
    /** The challenge the opponent was sent, for the card; null - none. */
    sent: OwnChallenge | null;
    /** "Cancel" on the card: withdraws the sent challenge's invitation. */
    withdrawSent: () => void;
    /** "Cancel" in the invitation panel: withdraws the board's invitation, and its card if it was the one sent. */
    withdrawInvite: () => void;
}

export function useDirectChallenge(options: DirectChallengeOptions): DirectChallenge {
    const {target, boardFree, createInvite, inviteCode, terms, send, cancelInvite, takeIntent, onFailure} = options;
    const pendingTarget = useRef<string | null>(null);
    const [sent, setSent] = useState<OwnChallenge | null>(null);
    const [asking, setAsking] = useState<string | null>(null);
    // The invitation the player withdrew: a challenge still on its way to the server must not bring its card back.
    const withdrawn = useRef<string | null>(null);

    useRouteIntent(target, (opponent) => {
        if (!boardFree) return NOT_NOW;
        setAsking(opponent);
    }, takeIntent);
    // A game that begins while the window is open (an accepted lobby challenge, a bot game) closes it: no challenge.
    useEffect(() => {
        if (!boardFree) setAsking(null);
    }, [boardFree]);
    const confirmAsk = useCallback(() => {
        if (!asking || !boardFree) return;
        pendingTarget.current = asking;
        setAsking(null);
        createInvite();
    }, [asking, boardFree, createInvite]);
    const dismissAsk = useCallback(() => setAsking(null), []);
    useEffect(() => {
        const opponent = pendingTarget.current;
        if (!opponent || !inviteCode) return;
        pendingTarget.current = null;
        const code = inviteCode;
        const card = {target: opponent, code, ...terms};
        send(opponent, code)
            .then(() => {
                if (withdrawn.current !== code) setSent({...card, since: Date.now()});
            })
            .catch(onFailure);
    }, [inviteCode]); // eslint-disable-line react-hooks/exhaustive-deps -- sends the challenge once, when its invitation exists

    const withdrawSent = () => {
        if (!sent) return;
        withdrawn.current = sent.code ?? null;
        cancelInvite(sent.code);
        setSent(null);
    };
    const withdrawInvite = () => {
        withdrawn.current = inviteCode;
        cancelInvite();
        if (sent?.code === inviteCode) setSent(null);
    };
    return {asking, confirmAsk, dismissAsk, sent, withdrawSent, withdrawInvite};
}
