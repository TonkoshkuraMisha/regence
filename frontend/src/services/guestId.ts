// --- FILE: frontend/src/services/guestId.ts ---
// The random id of a guest's browser (task 23.7, owner decision 28.11.2026: guests solve puzzles without an account). The
// server keeps a guest's active puzzle under this id (src/services/puzzles.py, Guest), so the solution never comes to the
// client; nothing else is tied to it. A UUID made once and kept in localStorage (regence_guest_id); without storage
// (private mode) it lives until the page is reloaded. Sent as the X-Guest-Id header (src/api/deps.py) only by requests
// that a guest may make, and only without a sign-in token.

import {getToken} from './authToken';

const STORAGE_KEY = 'regence_guest_id';
/** Header name the server reads (GUEST_ID_HEADER in src/api/deps.py). */
export const GUEST_ID_HEADER = 'X-Guest-Id';

let memoryId: string | null = null;

/** A version 4 UUID; crypto.randomUUID exists only in secure contexts, so the bytes are drawn by hand. */
function newId(): string {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

/** The guest id of this browser, made on the first call. */
export function guestId(): string {
    try {
        const saved = localStorage.getItem(STORAGE_KEY);
        if (saved) return saved;
        const id = memoryId ?? newId();
        localStorage.setItem(STORAGE_KEY, id);
        return id;
    } catch {
        memoryId = memoryId ?? newId();
        return memoryId;
    }
}

/** Headers of a guest-open request: the guest id when there is no sign-in token, otherwise none (the token is enough). */
export function guestHeaders(): Record<string, string> {
    return getToken() ? {} : {[GUEST_ID_HEADER]: guestId()};
}
