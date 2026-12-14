// System notifications (Web Push, task 24.2): turning them on and off on this device. On: the browser asks the player,
// subscribes at its push service with the installation's public key (GET /push/config; null - push is not set up on
// this site), the subscription goes to the server (POST /push/subscriptions) and the text templates of the current
// language go to the service worker's cache (services/pushTexts.ts, read by public/sw.js). Off: the browser unsubscribes
// and the server forgets the endpoint. Needs the service worker, so only in the build (services/pwa.ts).

import {apiChecked, apiRequest} from './http';
import {isString, nullable, shape} from './responseShape';
import {pushTemplates} from './pushTexts';
import type {MessageKey} from '../i18n';

/** The cache and the request key the service worker reads the templates from (the same names as in public/sw.js). */
export const PUSH_CACHE = 'push-texts';
export const PUSH_TEXTS_URL = '/__push-texts.json';

/**
 * What the settings can offer: unsupported - no service worker or push in this browser (or not in the build), off -
 * the site has no push key, denied - the player blocked notifications for the site, ready - push can be turned on.
 */
export type PushState = 'unsupported' | 'off' | 'denied' | 'ready';

export function pushSupported(win: Window = window): boolean {
    return 'serviceWorker' in win.navigator && 'PushManager' in win && 'Notification' in win;
}

/** The Notification API of the window (absent from the Window type). */
const notificationApi = (win: Window) => (win as Window & { Notification: typeof Notification }).Notification;

/** The push config, checked on arrival (task 48.16): a key that is not a string would break keyBytes mid-subscribe. */
const isPushConfig = shape<{ public_key: string | null }>({public_key: nullable(isString)});

export async function publicKey(): Promise<string | null> {
    return (await apiChecked('/push/config', isPushConfig)).public_key;
}

/** The base64url key as the bytes applicationServerKey wants. */
export function keyBytes(key: string): Uint8Array<ArrayBuffer> {
    const base64 = (key + '='.repeat((4 - (key.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/');
    const raw = atob(base64);
    const bytes = new Uint8Array(new ArrayBuffer(raw.length));
    for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
    return bytes;
}

export async function pushState(win: Window = window): Promise<PushState> {
    if (!pushSupported(win)) return 'unsupported';
    if (!(await publicKey())) return 'off';
    return notificationApi(win).permission === 'denied' ? 'denied' : 'ready';
}

/** The current subscription of this browser, if push is on here. */
export async function currentSubscription(win: Window = window): Promise<PushSubscription | null> {
    if (!pushSupported(win)) return null;
    const registration = await win.navigator.serviceWorker.ready;
    return registration.pushManager.getSubscription();
}

/**
 * Logging out on this device (cold audit 10.12, task 39.63): the browser drops its subscription at the push service, so
 * nothing more is delivered here; the server deletes its row on the next send (the push service answers 410). No call
 * to our server - it would need the token the logout is clearing - and no waiting on a service worker that may not be
 * registered (getRegistration, not ready). Never throws: a logout must not fail because of push.
 */
export async function dropPushSubscription(win: Window = window): Promise<void> {
    if (!pushSupported(win)) return;
    try {
        const registration = await win.navigator.serviceWorker.getRegistration();
        const subscription = await registration?.pushManager.getSubscription();
        await subscription?.unsubscribe();
    } catch {
        // nothing to undo: without a subscription there is nothing to deliver to
    }
}

/** Store the templates of the current language for the service worker (on turning on and on a language change). */
export async function storeTemplates(t: (key: MessageKey) => string, win: Window = window): Promise<void> {
    const cache = await win.caches.open(PUSH_CACHE);
    await cache.put(PUSH_TEXTS_URL, new Response(JSON.stringify(pushTemplates(t)), {
        headers: {'Content-Type': 'application/json'},
    }));
}

/** Turn push on: true - subscribed; false - the player did not allow notifications. */
export async function enablePush(t: (key: MessageKey) => string, win: Window = window): Promise<boolean> {
    const key = await publicKey();
    if (!key) return false;
    if (await notificationApi(win).requestPermission() !== 'granted') return false;
    const registration = await win.navigator.serviceWorker.ready;
    const subscription = await registration.pushManager.getSubscription()
        ?? await registration.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: keyBytes(key)});
    await storeTemplates(t, win);
    await apiRequest<void>('/push/subscriptions', {method: 'POST', body: JSON.stringify(subscription.toJSON())});
    return true;
}

/** Turn push off on this device. */
export async function disablePush(win: Window = window): Promise<void> {
    const subscription = await currentSubscription(win);
    if (!subscription) return;
    await apiRequest<void>('/push/subscriptions/remove', {method: 'POST', body: JSON.stringify({endpoint: subscription.endpoint})});
    await subscription.unsubscribe();
}
