// --- FILE: frontend/src/services/confirm.ts ---
// Asking the player to confirm an action (task 48.9): confirmAction(message) resolves true or false from our own window
// (components/ui/ConfirmHost.tsx, mounted once by App.tsx) instead of the browser's window.confirm, which blocks the page,
// ignores the site's look and in some WebViews and installed apps never appears - the action then silently did nothing.
// The message is a catalog text the caller has already translated. Only when no host is on the page (a component
// rendered alone in a unit test) does it fall back to the browser's window, so such tests keep working unchanged;
// tests/test_confirm_guard.py keeps every other window.confirm out of the client.

/** One question: the text and, optionally, the label of the confirming button (the default is common.confirmAction). */
export interface ConfirmRequest {
    message: string;
    confirmLabel?: string;
}

type Asker = (request: ConfirmRequest) => Promise<boolean>;

let asker: Asker | null = null;

/** Registers the window that answers (ConfirmHost on mount); null on unmount. */
export function setConfirmAsker(next: Asker | null): void {
    asker = next;
}

/** Asks the player; true - confirmed, false - cancelled or closed. */
export function confirmAction(message: string, options: Omit<ConfirmRequest, 'message'> = {}): Promise<boolean> {
    if (asker) return asker({message, ...options});
    return Promise.resolve(window.confirm(message));
}
