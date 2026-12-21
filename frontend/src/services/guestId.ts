// --- FILE: frontend/src/services/guestId.ts ---
// The random id of a guest's browser (task 23.7, owner decision 28.11.2026: guests solve puzzles without an account). The
// server keeps a guest's active puzzle under this id (src/services/puzzles.py, Guest), so the solution never comes to the
// client; nothing else is tied to it. A UUID made once and kept in localStorage (regence_guest_id); without storage
// (private mode) it lives until the page is reloaded. Sent as the X-Guest-Id header (src/api/deps.py) only by requests
// that a guest may make, and only without a sign-in token.

import {getToken} from './authToken';
import {randomUuid} from './randomId';

const STORAGE_KEY = 'regence_guest_id';
/** Header name the server reads (GUEST_ID_HEADER in src/api/deps.py). */
export const GUEST_ID_HEADER = 'X-Guest-Id';

let memoryId: string | null = null;

/** The guest id of this browser, made on the first call. */
export function guestId(): string {
    try {
        const saved = localStorage.getItem(STORAGE_KEY);
        if (saved) return saved;
        const id = memoryId ?? randomUuid();
        localStorage.setItem(STORAGE_KEY, id);
        return id;
    } catch {
        memoryId = memoryId ?? randomUuid();
        return memoryId;
    }
}

/** Headers of a guest-open request: the guest id when there is no sign-in token, otherwise none (the token is enough). */
export function guestHeaders(): Record<string, string> {
    return getToken() ? {} : {[GUEST_ID_HEADER]: guestId()};
}
