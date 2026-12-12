// System notifications (task 24.2): the stored templates give the service worker the same text and link as the bell
// for every push kind - checked by running the real public/sw.js push handler on a fake worker scope; the worker shows
// nothing while a tab is visible; enablePush subscribes with the server key, stores the templates and sends the
// subscription; the base64url key becomes the bytes applicationServerKey wants.

import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {makeI18n} from '../../i18n';
import {notificationText} from '../../components/social/SocialHeader';
import {notificationLink} from '../social';
import type {AppNotification} from '../social';
import {PUSH_TEXTS, pushTemplates} from '../pushTexts';
import {PUSH_CACHE, PUSH_TEXTS_URL, dropPushSubscription, enablePush, keyBytes} from '../push';

const PAYLOADS: Record<string, Record<string, unknown>> = {
    correspondence_challenge: {from: 'anna', days: 3},
    correspondence_accepted: {opponent: 'bob', game_id: 5},
    correspondence_move: {opponent: 'bob', game_id: 5},
    correspondence_draw: {opponent: 'bob', game_id: 5},
    correspondence_over: {result: '1-0', game_id: 5},
    correspondence_reminder: {opponent: 'bob', hours: 7, game_id: 5},
    simul_started: {host: 'master', simul_id: 8},
    club_assignment: {club: 'Juniors', title: 'Pins', club_id: 2},
    club_joined: {club: 'Juniors', username: 'ann', club_id: 2},
    post_comment: {from: 'carl', post_id: 12},
    event_invite: {title: 'Club Friday', event_id: 7},
    event_cancelled: {title: 'Club Friday', event_id: 7},
    event_removed: {title: 'Club Friday', event_id: 7, reason: 'no_show'},
};

type Handler = (event: unknown) => void;

/** Runs public/sw.js on a fake worker scope; returns its event handlers and the fakes. */
function loadWorker(templates: unknown, visible: boolean) {
    const handlers: Record<string, Handler> = {};
    const shown: { title: string; options: { body: string; data: { link: string } } }[] = [];
    const scope = {
        addEventListener: (name: string, handler: Handler) => {
            handlers[name] = handler;
        },
        clients: {matchAll: async () => (visible ? [{visibilityState: 'visible'}] : [])},
        registration: {showNotification: async (title: string, options: never) => shown.push({title, options})},
        location: {origin: 'https://regence.club'},
    };
    const cachesFake = {
        open: async () => ({match: async (url: string) => (url === PUSH_TEXTS_URL ? new Response(JSON.stringify(templates)) : undefined)}),
    };
    const source = readFileSync(resolve(__dirname, '../../../public/sw.js'), 'utf-8');
    new Function('self', 'caches', source)(scope, cachesFake);
    return {handlers, shown};
}

async function push(handlers: Record<string, Handler>, message: unknown) {
    let done: Promise<unknown> = Promise.resolve();
    handlers.push({data: {json: () => message}, waitUntil: (p: Promise<unknown>) => { done = p; }});
    await done;
}

afterEach(() => vi.unstubAllGlobals());

describe('push templates and the service worker', () => {
    const {t} = makeI18n('uk');

    it('covers every push kind with a payload sample', () => {
        expect(Object.keys(PAYLOADS).sort()).toEqual(Object.keys(PUSH_TEXTS).sort());
    });

    it('shows the same text and link as the bell', async () => {
        const {handlers, shown} = loadWorker(pushTemplates(t), false);
        for (const [kind, payload] of Object.entries(PAYLOADS)) {
            const n = {id: 1, kind, payload, created_at: '', read: false} as AppNotification;
            await push(handlers, {id: 1, kind, payload});
            const last = shown[shown.length - 1];
            expect(last.options.body).toBe(notificationText(n, t));
            expect(last.options.data.link).toBe(notificationLink(n));
        }
        expect(shown).toHaveLength(Object.keys(PAYLOADS).length);
    });

    it('stays silent while a tab is visible or the kind is unknown', async () => {
        const visible = loadWorker(pushTemplates(t), true);
        await push(visible.handlers, {id: 1, kind: 'correspondence_move', payload: PAYLOADS.correspondence_move});
        expect(visible.shown).toHaveLength(0);
        const hidden = loadWorker(pushTemplates(t), false);
        await push(hidden.handlers, {id: 2, kind: 'rematch', payload: {}});
        expect(hidden.shown).toHaveLength(0);
    });
});

describe('a click on the notification', () => {
    function clickWith(windows: unknown[]) {
        const handlers: Record<string, Handler> = {};
        const opened: string[] = [];
        const scope = {
            addEventListener: (name: string, handler: Handler) => {
                handlers[name] = handler;
            },
            clients: {matchAll: async () => windows, openWindow: async (url: string) => opened.push(url)},
        };
        const source = readFileSync(resolve(__dirname, '../../../public/sw.js'), 'utf-8');
        new Function('self', 'caches', source)(scope, {});
        let done: Promise<unknown> = Promise.resolve();
        handlers.notificationclick({notification: {close: () => undefined, data: {link: '/clubs/2'}},
            waitUntil: (p: Promise<unknown>) => { done = p; }});
        return {opened, done: () => done};
    }

    it('moves an open tab of the site to the page', async () => {
        const focus = vi.fn(async () => undefined);
        const navigate = vi.fn(async () => ({focus}));
        const {opened, done} = clickWith([{navigate, focus}]);
        await done();
        expect(navigate).toHaveBeenCalledWith('/clubs/2');
        expect(focus).toHaveBeenCalled();
        expect(opened).toEqual([]);
    });

    it('opens a new window when the tab cannot be moved or there is none', async () => {
        const refused = clickWith([{navigate: async () => { throw new TypeError('not controlled'); }, focus: async () => undefined}]);
        await refused.done();
        expect(refused.opened).toEqual(['/clubs/2']);
        const none = clickWith([]);
        await none.done();
        expect(none.opened).toEqual(['/clubs/2']);
    });
});

describe('enablePush', () => {
    it('turns the key into applicationServerKey bytes', () => {
        expect(Array.from(keyBytes('BAEC'))).toEqual([4, 1, 2]);
    });

    it('subscribes with the server key, stores the templates and sends the subscription', async () => {
        const stored: Record<string, string> = {};
        const subscribe = vi.fn(async () => ({toJSON: () => ({endpoint: 'https://push.example/1', keys: {p256dh: 'p', auth: 'a'}})}));
        const posted: unknown[] = [];
        vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
            if (init?.method === 'POST') posted.push(JSON.parse(String(init.body)));
            return {ok: true, status: url.endsWith('/config') ? 200 : 204, json: async () => ({public_key: 'BAEC'})} as Response;
        }));
        const win = {
            Notification: {requestPermission: async () => 'granted'},
            navigator: {serviceWorker: {ready: Promise.resolve({pushManager: {getSubscription: async () => null, subscribe}})}},
            caches: {open: async (name: string) => ({put: async (url: string, response: Response) => {
                stored[`${name}${url}`] = await response.text();
            }})},
        } as unknown as Window;
        expect(await enablePush(makeI18n('en').t, win)).toBe(true);
        expect(subscribe).toHaveBeenCalledWith({userVisibleOnly: true, applicationServerKey: keyBytes('BAEC')});
        expect(JSON.parse(stored[`${PUSH_CACHE}${PUSH_TEXTS_URL}`]).texts.correspondence_move.template).toContain('{opponent}');
        expect(posted).toEqual([{endpoint: 'https://push.example/1', keys: {p256dh: 'p', auth: 'a'}}]);
    });
});

describe('logging out on this device (task 39.63)', () => {
    const browser = (registration: unknown) => ({
        Notification: {}, PushManager: {},
        navigator: {serviceWorker: {getRegistration: async () => registration}},
    }) as unknown as Window;

    it('the browser drops its subscription, without a call to the server', async () => {
        const fetchMock = vi.fn();
        vi.stubGlobal('fetch', fetchMock);
        const unsubscribe = vi.fn(async () => true);
        await dropPushSubscription(browser({pushManager: {getSubscription: async () => ({unsubscribe})}}));
        expect(unsubscribe).toHaveBeenCalledTimes(1);
        expect(fetchMock).not.toHaveBeenCalled();
    });

    it('no worker, no subscription or a failure: the logout goes on', async () => {
        await expect(dropPushSubscription(browser(undefined))).resolves.toBeUndefined();
        await expect(dropPushSubscription(browser({pushManager: {getSubscription: async () => null}}))).resolves.toBeUndefined();
        const failing = {pushManager: {getSubscription: async () => ({unsubscribe: async () => { throw new Error('x'); }})}};
        await expect(dropPushSubscription(browser(failing))).resolves.toBeUndefined();
    });
});
