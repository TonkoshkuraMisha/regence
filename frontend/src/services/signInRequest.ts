// --- FILE: frontend/src/services/signInRequest.ts ---
// A request to open the sign-in window from any component (task 23.7, guest access): a guest plays bots and solves
// puzzles without an account, and an action that needs one (accepting a challenge, watching a game, searching for an
// opponent) asks for sign-in instead of failing silently. The component dispatches a window event; App.tsx listens to
// it and opens AuthModal, so no component needs the app's modal state. No network and no storage.

/** Name of the window event App.tsx listens to. */
export const SIGN_IN_REQUEST_EVENT = 'regence:sign-in-request';

/** Asks the app to open the sign-in window. */
export function requestSignIn(): void {
    window.dispatchEvent(new Event(SIGN_IN_REQUEST_EVENT));
}
