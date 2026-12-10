// The service worker's asset cache (public/sw.js; cold review 08.12, E-3, task 45.19): a Vite build file with a hash in
// its name stays cache-first, while an unhashed image (pieces, textures) is served from the cache at once and refreshed
// from the network behind it - a replaced image used to never reach a returning visitor.
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {afterEach, describe, expect, it, vi} from 'vitest';

type Handler = (event: unknown) => void;

function loadWorker(cached: Record<string, string>) {
    const handlers: Record<string, Handler> = {};
    const stored: Record<string, string> = {...cached};
    const cache = {
        put: async (request: Request, response: Response) => { stored[new URL(request.url).pathname] = await response.text(); },
        keys: async () => [],
        delete: async () => true,
    };
    const scope = {
        addEventListener: (name: string, handler: Handler) => { handlers[name] = handler; },
        location: {origin: 'https://regence.club'},
    };
    const cachesFake = {
        match: async (request: Request) => {
            const body = stored[new URL(request.url).pathname];
            return body === undefined ? undefined : new Response(body);
        },
        open: async () => cache,
    };
    const source = readFileSync(resolve(__dirname, '../../../public/sw.js'), 'utf-8');
    new Function('self', 'caches', source)(scope, cachesFake);
    return {handlers, stored};
}

async function get(handlers: Record<string, Handler>, path: string): Promise<{body: string; behind: Promise<unknown>}> {
    // No pre-rejected promise here: one never awaited is an unhandled rejection that fails the whole Vitest run.
    const event: {answer?: Promise<Response>; behind: Promise<unknown>} = {behind: Promise.resolve()};
    handlers.fetch({
        request: new Request(`https://regence.club${path}`),
        respondWith: (p: Promise<Response>) => { event.answer = p; },
        waitUntil: (p: Promise<unknown>) => { event.behind = p; },
    });
    if (!event.answer) throw new Error(`the worker did not answer ${path}`);
    return {body: await (await event.answer).text(), behind: event.behind};
}

afterEach(() => vi.unstubAllGlobals());

/** A same-origin answer as the browser gives it (type "basic"; a Response built in Node is "default"). */
function sameOrigin(body: string): Response {
    const make = (): Response => new Response(body, {status: 200});
    const response = make();
    Object.defineProperty(response, 'type', {value: 'basic'});
    Object.defineProperty(response, 'clone', {value: () => make()});
    return response;
}

describe('the asset cache of the service worker', () => {
    it('an unhashed image comes from the cache at once and is refreshed for the next time', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => sameOrigin('new pawn')));
        const {handlers, stored} = loadWorker({'/assets/pieces/classic/wP.svg': 'old pawn'});
        const first = await get(handlers, '/assets/pieces/classic/wP.svg');
        expect(first.body).toBe('old pawn');                 // no wait on the network
        await first.behind;
        expect(stored['/assets/pieces/classic/wP.svg']).toBe('new pawn');
        expect((await get(handlers, '/assets/pieces/classic/wP.svg')).body).toBe('new pawn');
    });

    it('a hashed build file stays cache-first: no request once it is cached', async () => {
        const fetchMock = vi.fn(async () => sameOrigin('fresh'));
        vi.stubGlobal('fetch', fetchMock);
        const {handlers} = loadWorker({'/assets/index-B_s-y6Uj.js': 'built'});
        expect((await get(handlers, '/assets/index-B_s-y6Uj.js')).body).toBe('built');
        expect(fetchMock).not.toHaveBeenCalled();
    });

    it('an image not cached yet comes from the network', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => sameOrigin('texture')));
        const {handlers, stored} = loadWorker({});
        expect((await get(handlers, '/assets/textures/oak.webp')).body).toBe('texture');
        expect(stored['/assets/textures/oak.webp']).toBe('texture');
    });
});
