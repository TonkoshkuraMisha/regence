// --- FILE: frontend/src/services/failures.ts ---
// Errors are never silent (task 36.8, engineering standard: "no silent catch"; CLAUDE.md "Errors explicitly"). A failed
// request is handled in one of two explicit ways, chosen where it is caught:
// * showFailure(fallback) - the player asked for something (a click, a save, the page's main data): a short notice
//   appears at the bottom of the screen (components/ui/FailureToasts.tsx) with the server's error code text or the
//   fallback text; the same text twice within SAME_TEXT_GAP_MS is shown once, so a dropped connection does not flood it.
// * quietFailure(context) - an optional extra (a badge, a card, a poll, a hint): the page works without it, so the
//   player is not disturbed, but the failure is logged with its context.
// Both return null, so `.catch(...)` keeps a value type (T | null) where a caller needs one. A test
// (src/__tests__/noSilentCatch.test.ts) forbids a catch handler that returns nothing and logs nothing in client code.

import type {MessageKey, UiMessage} from '../i18n';
import {errorMessage} from './apiErrors';

/** A notice on screen. */
export interface FailureNotice {
    id: number;
    message: UiMessage;
}

/** How long a notice stays, ms. */
export const FAILURE_SHOW_MS = 6000;
/** The same text within this gap is not repeated, ms. */
const SAME_TEXT_GAP_MS = 4000;
/** At most this many notices at once; an older one gives way. */
const MAX_SHOWN = 3;

let notices: FailureNotice[] = [];
let nextId = 1;
const lastShown = new Map<string, number>();
const listeners = new Set<() => void>();

function emit(): void {
    listeners.forEach((listener) => listener());
}

/** Subscribe to the list of notices (for useSyncExternalStore). */
export function subscribeFailures(listener: () => void): () => void {
    listeners.add(listener);
    return () => listeners.delete(listener);
}

/** The notices now on screen (a stable array until it changes). */
export function getFailures(): FailureNotice[] {
    return notices;
}

/** Remove a notice (its close button or its timer). */
export function dismissFailure(id: number): void {
    if (!notices.some((notice) => notice.id === id)) return;
    notices = notices.filter((notice) => notice.id !== id);
    emit();
}

/** Show a notice now (the same text within SAME_TEXT_GAP_MS is skipped). */
export function pushFailure(message: UiMessage, now = Date.now()): void {
    const key = JSON.stringify(message);
    const before = lastShown.get(key);
    if (before !== undefined && now - before < SAME_TEXT_GAP_MS) return;
    lastShown.set(key, now);
    const notice = {id: nextId++, message};
    notices = [...notices, notice].slice(-MAX_SHOWN);
    emit();
    setTimeout(() => dismissFailure(notice.id), FAILURE_SHOW_MS);
}

/** A catch handler for something the player asked for: shows a notice and logs the error. */
export function showFailure(fallback: MessageKey = 'common.actionFailed'): (err: unknown) => null {
    return (err: unknown) => {
        console.warn('Request failed:', err);
        pushFailure(errorMessage(err, fallback));
        return null;
    };
}

/** A catch handler for an optional extra: the page works without it; the failure is logged with its context. */
export function quietFailure(context: string): (err: unknown) => null {
    return (err: unknown) => {
        console.warn(`Optional request failed (${context}):`, err);
        return null;
    };
}

/** For tests: forget the notices and the repeat memory. */
export function resetFailures(): void {
    notices = [];
    lastShown.clear();
    emit();
}
