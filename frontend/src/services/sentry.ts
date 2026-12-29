// --- FILE: frontend/src/services/sentry.ts ---
// Sentry on the page (project regence-web): collecting unhandled errors and render errors with request tracing.
// Enabled only when VITE_SENTRY_DSN is set (at build time; for development — frontend/.env, for production —
// the build argument in frontend/Dockerfile): without it the module does nothing and makes no network calls.
//
// What is NOT enabled: Session Replay and personal data collection (off by default in @sentry/react 11) — recording the player's screen would contradict
// the "Privacy" summary (components/PrivacyPage.tsx). Our own investigation of "the page suddenly reloaded" —
// reports and the event trail in clientErrors.ts / breadcrumbs.ts (they go to our server log, not to Sentry).
// The X-Request-ID request number sent by http.ts is visible in the trace and links a Sentry event to the server log.
// Every event, transaction and breadcrumb passes services/sentryScrub.ts first (task 41.12): e-mails, IPs and tokens
// masked, the user only as an id, no cookies or auth headers.

// The Sentry library is a separate chunk loaded only when a DSN is set (task 36.6: it was a third of the first bundle on
// every page, even in builds without Sentry). The chunk is services/sentryLib.ts, which names the parts used, so the
// unused ones are left out of it (task 45.21). Render errors caught before it arrives wait in a short queue.

import {scrubEvent, scrubValue} from './sentryScrub';

type SentryModule = typeof import('./sentryLib');

/** Share of requests traced: in development — all, in production — one tenth (at first, later tuned to load). */
const TRACES_SAMPLE_RATE_PROD = 0.1;
/** How many render errors are kept while the library is still loading. */
const EARLY_ERRORS_MAX = 10;

let sentry: SentryModule | null = null;
const early: [Error, string][] = [];

/** Whether Sentry is enabled in this build (a DSN is set). */
export function sentryEnabled(dsn: string | undefined = import.meta.env.VITE_SENTRY_DSN): boolean {
    return Boolean(dsn);
}

function send(module: SentryModule, error: Error, componentStack: string): void {
    module.captureException(error, {contexts: {react: {componentStack}}});
}

/**
 * Starts Sentry if a DSN is set; returns whether it is starting. The library is loaded in the background; the returned
 * promise (for tests) settles when it is initialised. Called once from main.tsx.
 */
export function initSentry(dsn: string | undefined = import.meta.env.VITE_SENTRY_DSN): { started: boolean; ready: Promise<void> } {
    if (!sentryEnabled(dsn)) return {started: false, ready: Promise.resolve()};
    const ready = import('./sentryLib').then((module) => {
        module.init({
            dsn,
            environment: import.meta.env.MODE,
            tracesSampleRate: import.meta.env.PROD ? TRACES_SAMPLE_RATE_PROD : 1.0,
            integrations: [module.browserTracingIntegration()],
            beforeSend: (event) => scrubEvent(event),
            beforeSendTransaction: (event) => scrubEvent(event),
            beforeBreadcrumb: (crumb) => scrubValue(crumb),
        });
        sentry = module;
        for (const [error, stack] of early.splice(0)) send(module, error, stack);
    }).catch((err: unknown) => {
        // Monitoring must never break the page: without the chunk the site works, errors just are not reported.
        console.warn('Sentry did not load:', err);
    });
    return {started: true, ready};
}

/** Passes a caught render error to Sentry (page error boundary); without a DSN — does nothing. */
export function captureRenderError(error: Error, componentStack?: string | null): void {
    if (!sentryEnabled()) return;
    if (sentry) {
        send(sentry, error, componentStack ?? '');
    } else if (early.length < EARLY_ERRORS_MAX) {
        early.push([error, componentStack ?? '']);
    }
}
