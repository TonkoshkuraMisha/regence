// A random id for the client's own records (task 48.13, step 33): a move's command id (the server drops a resent move by
// it, ws_protocol.py, at most MAX_CODE_CHARS = 64), a bot game's save id (api/bots.py: 8-64 of [A-Za-z0-9-]) and the
// guest id (services/guestId.ts). One version 4 UUID from crypto.getRandomValues, which works on every page; the former
// copies fell back to Math.random where crypto.randomUUID is missing (it exists only on secure pages).

/** A version 4 UUID: 36 characters of [0-9a-f-]. */
export function randomUuid(): string {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}
