// The player's own open challenge in the lobby (task 41.26; task 48.13, step 22). The lobby list from the server holds
// the player's own row too: it is taken out of the list the player sees and shown as the card "Your challenge" with the
// terms the others see and the time since the search began. When the server still lists the challenge but this page does
// not know it is searching - the page was reloaded, or the browser froze the tab and reloaded it (owner's report of
// 06.12.2026) - the search is shown again, so the challenge can be seen and cancelled. The pure rules are
// ownChallengeCard and searchOf; the lobby list comes from useGameSocket.

import {useEffect, useState} from 'react';
import type {OwnChallenge} from '../OwnChallengeCard';
import type {QueuePlayer} from '../types';
import type {ChallengeTerms} from './useDirectChallenge';

/** The search a lobby row stands for, as useGameSocket.resumeSearch takes it. */
export interface SearchTerms {
    base_time_ms: number;
    increment_ms: number;
    rated: boolean;
}

/** The search of the player's lobby row (a row without `rated` is a rated challenge). */
export function searchOf(entry: QueuePlayer): SearchTerms {
    return {base_time_ms: entry.base_time_ms, increment_ms: entry.increment_ms, rated: entry.rated !== false};
}

/** A challenge the server took down on its own (challenge_withdrawn, task 39.189: the fair-play flag). */
export interface WithdrawnChallenge {
    rated?: boolean;
    base_time_ms?: number | string;
    increment_ms?: number | string;
}

/**
 * Whether the server's withdrawal is this tab's search: a rated search on the same time control. A casual search, or
 * one on other terms, is another challenge (the flag leaves casual ones in the lobby) and goes on.
 */
export function isWithdrawnSearch(search: SearchTerms, withdrawn: WithdrawnChallenge): boolean {
    return search.rated && withdrawn.rated === true && search.base_time_ms === Number(withdrawn.base_time_ms)
        && search.increment_ms === Number(withdrawn.increment_ms);
}

/** The card of the player's open challenge: the terms of the lobby row, or the board's terms until the row arrives. */
export function ownChallengeCard(entry: QueuePlayer | null, terms: ChallengeTerms, since: number): OwnChallenge {
    return {
        target: null,
        baseMs: entry?.base_time_ms ?? terms.baseMs,
        incrementMs: entry?.increment_ms ?? terms.incrementMs,
        rated: entry?.rated ?? terms.rated,
        since,
    };
}

export interface OwnLobbyChallengeOptions {
    queuePlayers: QueuePlayer[];
    userId: number | null | undefined;
    isSearching: boolean;
    gameRunning: boolean;
    resumeSearch: (search: SearchTerms) => void;
    /** The board's terms of the next game, shown until the server lists the challenge. */
    terms: ChallengeTerms;
}

export interface OwnLobbyChallenge {
    /** The player's own lobby row; null - the server lists none. */
    entry: QueuePlayer | null;
    /** The lobby without the player's own row. */
    others: QueuePlayer[];
    card: OwnChallenge;
}

export function useOwnLobbyChallenge(options: OwnLobbyChallengeOptions): OwnLobbyChallenge {
    const {queuePlayers, userId, isSearching, gameRunning, resumeSearch, terms} = options;
    // From the moment the search began.
    const [since, setSince] = useState<number>(() => Date.now());
    useEffect(() => {
        if (isSearching) setSince(Date.now());
    }, [isSearching]);
    // A hidden child's row has no user id (task 39.214a): with no viewer id yet (a guest, the profile still loading)
    // null === null would make it this viewer's own challenge (review of 39.214a).
    const mine = (p: QueuePlayer) => userId != null && p.user_id === userId;
    const entry = queuePlayers.find(mine) ?? null;
    useEffect(() => {
        if (!entry || isSearching || gameRunning) return;
        resumeSearch(searchOf(entry));
    }, [entry, isSearching, gameRunning, resumeSearch]);
    return {
        entry,
        others: queuePlayers.filter((p) => !mine(p)),
        card: ownChallengeCard(entry, terms, since),
    };
}
