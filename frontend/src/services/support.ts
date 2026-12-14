// --- FILE: frontend/src/services/support.ts ---
// Supporting the project (task 25.4): the ways to support (platform links and crypto wallets from the server setting
// SUPPORT_METHODS), the player's sponsor badge and claims, and a new claim for the moderators. Routes in
// src/api/support.py, rules in src/services/sponsors.py. Both answers are checked on arrival against the rows the server
// builds (task 48.16): a broken one is the page's error line, not a crash.

import {apiChecked} from './http';
import {arrayOf, isBoolean, isNumber, isString, nullable, shape} from './responseShape';
import type {Guard} from './responseShape';

/** One way to support; key is what a claim names. */
export interface SupportMethod {
    key: string;
    kind: 'patreon' | 'kofi' | 'buymeacoffee' | 'link' | 'crypto';
    url?: string;
    network?: string;
    address?: string;
}

/** A claim "I have supported": open until a moderator decides (grant_sponsor gives the badge). */
export interface SponsorClaim {
    id: number;
    method: string;
    reference: string | null;
    status: 'open' | 'resolved';
    action: string | null;
    created_at: string | null;
}

export interface SupportInfo {
    methods: SupportMethod[];
    /** The viewer already has the badge. */
    sponsor: boolean;
    /** The viewer's claims, newest first (empty for a guest). */
    claims: SponsorClaim[];
}

/**
 * The ways to support, the badge and the viewer's claims (src/services/sponsors.py methods, my_claims). A kind or a status
 * word is checked as a string; a link's URL and a wallet's network and address are checked when present.
 */
export const isSupportInfo: Guard<SupportInfo> = shape<SupportInfo>({
    methods: arrayOf(shape<SupportMethod>({key: isString, kind: isString}, {url: isString, network: isString, address: isString})),
    sponsor: isBoolean,
    claims: arrayOf(shape<SponsorClaim>({
        id: isNumber, method: isString, reference: nullable(isString), status: isString, action: nullable(isString),
        created_at: nullable(isString),
    })),
});

/** A new claim's id (src/api/support.py). */
const isClaimCreated: Guard<{ id: number }> = shape<{ id: number }>({id: isNumber});

export const supportApi = {
    get: () => apiChecked('/support', isSupportInfo),
    claim: (method: string, reference: string) => apiChecked('/support/claims', isClaimCreated, {
        method: 'POST', body: JSON.stringify({method, reference}),
    }),
};
