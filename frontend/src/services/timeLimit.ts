// --- FILE: frontend/src/services/timeLimit.ts ---
// A time limit for a network request (tasks 39.28, 39.29). fetch has no timeout of its own: in a dropped or half-open
// network a request can hang for minutes, and whatever waits for it (the WebSocket reconnect, the session refresh, the
// server poll) waits too. The request gets an AbortSignal that fires after `ms`; the limit covers everything `run`
// awaits - the headers and the body - and the timer is cleared on any outcome.

/** Runs `run` with a signal that aborts after `ms` (with `reason` as the error); the timer never outlives the call. */
export async function withTimeLimit<T>(ms: number, reason: string, run: (signal: AbortSignal) => Promise<T>): Promise<T> {
    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(new Error(reason)), ms);
    try {
        return await run(abort.signal);
    } finally {
        clearTimeout(timer);
    }
}
