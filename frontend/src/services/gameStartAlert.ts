// --- FILE: frontend/src/services/gameStartAlert.ts ---
// "Your game has started" while the player looks elsewhere (task 44.15, owner request of 09.12.2026): an accepted
// challenge, a lobby match or a tournament or arena round starts and the clock runs, but the player is in another tab or
// program and hears only the quiet start chime. When one's own game starts with no move yet and the tab is hidden
// (document.hidden), this plays a louder signal of its own (soundEngine 'your_game', silent when the sound is off), shows
// a system notification if the browser already allows them (the permission push.ts asks for; nothing is asked here), and
// makes the tab title blink until the tab is shown again. A visible tab gets the ordinary start sound only.
// Setting: regence_game_start_alert in localStorage ("0" - off; on by default), the switch in Settings -> Sound. It
// stays in the browser and is not sent to the server. Called from useGameSocket's match_found.

import {readStored, writeStored} from './storage';
import {soundEngine} from './soundEngine';

const STORAGE_KEY = 'regence_game_start_alert';
/** How often the tab title swaps between the alert and the page's own title, ms. */
export const TITLE_BLINK_MS = 1000;
/** One notification per game start: a new one replaces an old one with the same tag instead of stacking. */
const NOTIFICATION_TAG = 'regence-game-start';

/** Whether the player keeps the signal on (default: on). */
export function gameStartAlertEnabled(): boolean {
    return readStored(STORAGE_KEY) !== '0';
}

/** Turns the signal on or off for this browser. */
export function setGameStartAlert(enabled: boolean): void {
    writeStored(STORAGE_KEY, enabled ? '1' : '0');
}

/** The text of the alert in the player's language: the blinking title and the notification. */
export interface GameStartTexts {
    title: string;
    body: string;
}

/** What the alert touches; tests pass their own. */
export interface AlertDeps {
    doc: Document;
    play: () => void;
    notify: (texts: GameStartTexts) => void;
}

function systemNotification({title, body}: GameStartTexts): void {
    const api = (window as Window & { Notification?: typeof Notification }).Notification;
    if (!api || api.permission !== 'granted') return;
    try {
        new api(title, {body, tag: NOTIFICATION_TAG});
    } catch {
        // Some mobile browsers allow notifications only through the service worker: the sound and the title still go.
    }
}

const DEFAULT_DEPS = (): AlertDeps => ({doc: document, play: () => soundEngine.play('your_game'), notify: systemNotification});

/** A title blink in progress: stopped when the tab is shown, or by a newer alert. */
let stopBlinking: (() => void) | null = null;

/**
 * Signals a game start to a player who is not looking: true when it did (the caller then skips the ordinary start
 * sound), false for a visible tab or with the signal off.
 */
export function alertGameStart(texts: GameStartTexts, deps: AlertDeps = DEFAULT_DEPS()): boolean {
    const {doc} = deps;
    if (!gameStartAlertEnabled() || !doc.hidden) return false;
    deps.play();
    deps.notify(texts);
    stopBlinking?.();
    const ownTitle = doc.title;
    doc.title = texts.title;
    const timer = setInterval(() => {
        doc.title = doc.title === texts.title ? ownTitle : texts.title;
    }, TITLE_BLINK_MS);
    const onVisible = () => {
        if (!doc.hidden) stop();
    };
    const stop = () => {
        clearInterval(timer);
        doc.removeEventListener('visibilitychange', onVisible);
        doc.title = ownTitle;
        stopBlinking = null;
    };
    doc.addEventListener('visibilitychange', onVisible);
    stopBlinking = stop;
    return true;
}
