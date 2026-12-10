// --- FILE: frontend/public/sw.js ---
// Service worker of the app (task 24.2). The task is modest: installation to the home screen and an honest offline page, not
// play without a network: games, puzzles and review live on the server.
//
// * Page navigations: network first; without a network, /offline.html (in both languages, its own script: CSP forbids
//   inline ones).
// * Build files (/assets/<name>-<hash>.<ext>): from the cache if already loaded - a Vite build name with a hash never
//   changes. Other files there and the icons (pieces, textures, patterns: public/assets keeps their names) are served
//   from the cache at once and refreshed from the network behind it (stale-while-revalidate, cold review 08.12, E-3,
//   task 45.19): served cache-first forever, a replaced image never reached a returning visitor.
// * /api/ and everything foreign are not touched: server responses must not go stale in a cache.
// * System notifications (Web Push, task 24.2): the message carries only the notification kind and payload; the text and
//   the link come from the templates of the player's language that the client stored in the PUSH_CACHE cache
//   (services/push.ts, services/pushTexts.ts). Nothing is shown while a tab of the site is visible: its bell shows it.
// A new file version (VERSION) deletes the old caches on the next open (the push templates are kept).

const VERSION = 'v1';
const SHELL_CACHE = `regence-shell-${VERSION}`;
const ASSET_CACHE = `regence-assets-${VERSION}`;
const OFFLINE_URL = '/offline.html';
const SHELL = [OFFLINE_URL, '/offline.js', '/favicon.svg', '/icons/icon-192.png', '/manifest.webmanifest'];
// How many files to keep in the image and build cache: old build versions and rare pieces are evicted.
const ASSET_LIMIT = 300;
// The push templates: the same names as PUSH_CACHE and PUSH_TEXTS_URL in services/push.ts.
const PUSH_CACHE = 'push-texts';
const PUSH_TEXTS_URL = '/__push-texts.json';
const PUSH_TITLE = 'Regence';
const PUSH_ICON = '/icons/icon-192.png';

self.addEventListener('install', (event) => {
    event.waitUntil(caches.open(SHELL_CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
    event.waitUntil(
        caches.keys()
            .then((keys) => Promise.all(keys
                // Caches of the former platform name (michess-..., before 18.11.2026) are deleted too.
                .filter((key) => (key.startsWith('regence-') || key.startsWith('michess-')) && key !== SHELL_CACHE && key !== ASSET_CACHE)
                .map((key) => caches.delete(key))))
            .then(() => self.clients.claim()),
    );
});

async function trim(cache) {
    const keys = await cache.keys();
    await Promise.all(keys.slice(0, Math.max(0, keys.length - ASSET_LIMIT)).map((key) => cache.delete(key)));
}

// A Vite build file: the name ends in a content hash (8 characters), so it never changes under the same URL.
const HASHED_BUILD_FILE = /^\/assets\/[^/]+-[A-Za-z0-9_-]{8}\.[a-z0-9]+$/;

async function store(request, response) {
    if (response.ok && response.type === 'basic') {
        const cache = await caches.open(ASSET_CACHE);
        await cache.put(request, response.clone());
        trim(cache).catch(() => undefined);
    }
    return response;
}

// An unhashed file: the cached copy at once (no wait on the network for a piece or a texture), and a fresh copy fetched
// behind it for the next time; without a cached copy, the network.
async function cachedThenRefreshed(request, event) {
    const cached = await caches.match(request);
    const refreshed = fetch(request).then((response) => store(request, response)).catch(() => undefined);
    if (cached) {
        event.waitUntil(refreshed);
        return cached;
    }
    return (await refreshed) ?? Response.error();
}

async function fromCacheOrNetwork(request) {
    // First in all caches: the offline page files are in the shell cache.
    const cached = await caches.match(request);
    if (cached) return cached;
    const cache = await caches.open(ASSET_CACHE);
    const response = await fetch(request);
    if (response.ok && response.type === 'basic') {
        await cache.put(request, response.clone());
        trim(cache).catch(() => undefined);
    }
    return response;
}

async function pageOrOffline(request) {
    try {
        return await fetch(request);
    } catch {
        const offline = await caches.match(OFFLINE_URL);
        return offline ?? Response.error();
    }
}

const FIELD = /\{(\w+)\}/g;

function fill(template, values, encode) {
    return template.replace(FIELD, (whole, name) => {
        if (!(name in values)) return whole;
        const value = String(values[name]);
        return encode ? encodeURIComponent(value) : value;
    });
}

async function pushView(message) {
    const stored = await caches.open(PUSH_CACHE).then((cache) => cache.match(PUSH_TEXTS_URL)).catch(() => undefined);
    const templates = stored ? await stored.json().catch(() => null) : null;
    const entry = templates?.texts?.[message.kind];
    if (!entry) return null;
    const payload = message.payload || {};
    const params = Object.fromEntries(Object.entries(entry.params).map(([param, field]) => [param, payload[field] ?? '']));
    return {body: fill(entry.template, params, false), link: fill(entry.link, payload, true)};
}

async function showPush(message) {
    const windows = await self.clients.matchAll({type: 'window', includeUncontrolled: true});
    if (windows.some((client) => client.visibilityState === 'visible')) return;
    const view = await pushView(message);
    if (!view) return;
    await self.registration.showNotification(PUSH_TITLE, {
        body: view.body, icon: PUSH_ICON, tag: `regence-${message.id ?? message.kind}`, data: {link: view.link},
    });
}

self.addEventListener('push', (event) => {
    let message = null;
    try {
        message = event.data ? event.data.json() : null;
    } catch {
        message = null;
    }
    if (message) event.waitUntil(showPush(message));
});

// A click opens the notification's page: in a tab of the site this worker controls (navigate works only there), else in a
// new window - also when the navigation fails, so a click never does nothing.
async function openLink(link) {
    const windows = await self.clients.matchAll({type: 'window'});
    const open = windows.find((client) => 'navigate' in client && 'focus' in client);
    if (open) {
        try {
            const moved = await open.navigate(link);
            return await (moved || open).focus();
        } catch {
            // fall through to a new window
        }
    }
    return self.clients.openWindow(link);
}

self.addEventListener('notificationclick', (event) => {
    event.notification.close();
    event.waitUntil(openLink(event.notification.data?.link || '/'));
});

self.addEventListener('fetch', (event) => {
    const {request} = event;
    if (request.method !== 'GET') return;
    const url = new URL(request.url);
    if (url.origin !== self.location.origin || url.pathname.startsWith('/api/')) return;
    if (request.mode === 'navigate') {
        event.respondWith(pageOrOffline(request));
        return;
    }
    if (HASHED_BUILD_FILE.test(url.pathname) || SHELL.includes(url.pathname)) {
        event.respondWith(fromCacheOrNetwork(request));
    } else if (url.pathname.startsWith('/assets/') || url.pathname.startsWith('/icons/')) {
        event.respondWith(cachedThenRefreshed(request, event));
    }
});
