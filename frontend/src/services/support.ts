// --- FILE: frontend/src/services/support.ts ---
// Supporting the project (task 25.4): the ways to support (platform links and crypto wallets from the server setting
// SUPPORT_METHODS), the player's sponsor badge and claims, and a new claim for the moderators. Routes in
// src/api/support.py, rules in src/services/sponsors.py.

import {apiRequest} from './http';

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

export const supportApi = {
    get: () => apiRequest<SupportInfo>('/support'),
    claim: (method: string, reference: string) => apiRequest<{ id: number }>('/support/claims', {
        method: 'POST', body: JSON.stringify({method, reference}),
    }),
};
