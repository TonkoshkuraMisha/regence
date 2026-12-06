// --- FILE: frontend/src/services/timeLimit.ts ---
// A time limit for a network request (tasks 39.28, 39.29). fetch has no timeout of its own: in a dropped or half-open
// network a request can hang for minutes, and whatever waits for it (the WebSocket reconnect, the session refresh, the
// server poll) waits too. The request gets an AbortSignal that fires after `ms`; the limit covers everything `run`
// awaits - the headers and the body - and the timer is cleared on any outcome.

/**
 * Runs `run` with a signal that aborts after `ms` (with `reason` as the error), or at once when `outer` aborts (the
 * caller gave up - e.g. a React effect was cleaned up); the timer and the listener never outlive the call.
 */
export async function withTimeLimit<T>(ms: number, reason: string, run: (signal: AbortSignal) => Promise<T>,
                                       outer?: AbortSignal): Promise<T> {
    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(new Error(reason)), ms);
    const giveUp = () => abort.abort(outer?.reason);
    if (outer?.aborted) giveUp();
    else outer?.addEventListener('abort', giveUp);
    try {
        return await run(abort.signal);
    } finally {
        clearTimeout(timer);
        outer?.removeEventListener('abort', giveUp);
    }
}
