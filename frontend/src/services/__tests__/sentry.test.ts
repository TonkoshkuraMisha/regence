// --- FILE: frontend/src/services/__tests__/sentry.test.ts ---
// Sentry on the page (services/sentry.ts): without a DSN nothing starts and nothing goes to the network; with a DSN — initialization without
// personal data and without screen recording, loaded as a separate chunk; a render error goes to Sentry only when the DSN
// is enabled, and an error caught before the library arrived is sent once it has (task 36.6).

import {beforeEach, describe, expect, it, vi} from 'vitest';

const init = vi.fn();
const captureException = vi.fn();
vi.mock('@sentry/react', () => ({
    init: (options: unknown) => init(options),
    captureException: (...args: unknown[]) => captureException(...args),
    browserTracingIntegration: () => ({name: 'tracing'}),
}));

import {captureRenderError, initSentry, sentryEnabled} from '../sentry';

beforeEach(() => {
    init.mockClear();
    captureException.mockClear();
    vi.unstubAllEnvs();
    vi.stubEnv('VITE_SENTRY_DSN', '');  // we do not depend on the DSN in the developer's frontend/.env
});

describe('initSentry', () => {
    it('without a DSN does not start Sentry', () => {
        expect(sentryEnabled('')).toBe(false);
        expect(initSentry('').started).toBe(false);
        expect(init).not.toHaveBeenCalled();
    });

    it('with a DSN starts without personal data and without screen recording', async () => {
        const run = initSentry('https://key@o1.ingest.de.sentry.io/2');
        expect(run.started).toBe(true);
        await run.ready;
        const options = init.mock.calls[0][0] as Record<string, unknown>;
        expect(options).toMatchObject({dsn: 'https://key@o1.ingest.de.sentry.io/2'});
        expect(options).not.toHaveProperty('sendDefaultPii', true);
        expect(JSON.stringify(Object.keys(options))).not.toMatch(/replay/i);
        expect(options.tracesSampleRate).toBe(1.0); // not production in tests
        // Task 41.12: personal data is masked before anything leaves the page.
        const beforeSend = options.beforeSend as (event: object) => object;
        expect(beforeSend({user: {id: 4, email: 'kid@example.org'}, message: 'mail kid@example.org'}))
            .toEqual({user: {id: 4}, message: 'mail k***@example.org'});
        const beforeBreadcrumb = options.beforeBreadcrumb as (crumb: object) => object;
        expect(beforeBreadcrumb({category: 'navigation', data: {to: '/reset?token=abc123'}}))
            .toEqual({category: 'navigation', data: {to: '/reset?token=[masked]'}});
    });
});

describe('captureRenderError', () => {
    it('without a DSN sends nothing', () => {
        captureRenderError(new Error('x'), 'stack');
        expect(captureException).not.toHaveBeenCalled();
    });

    it('with a DSN sends an error with the component stack, also one caught before the library arrived', async () => {
        vi.stubEnv('VITE_SENTRY_DSN', 'https://key@o1.ingest.de.sentry.io/2');
        const early = new Error('before load');
        captureRenderError(early, 'in Early');
        await initSentry('https://key@o1.ingest.de.sentry.io/2').ready;
        expect(captureException).toHaveBeenCalledWith(early, {contexts: {react: {componentStack: 'in Early'}}});
        const error = new Error('render failed');
        captureRenderError(error, 'in Page');
        expect(captureException).toHaveBeenCalledWith(error, {contexts: {react: {componentStack: 'in Page'}}});
    });
});
