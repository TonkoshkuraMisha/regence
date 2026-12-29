// --- FILE: frontend/src/services/sentryLib.ts ---
// The parts of @sentry/react the page uses, named one by one (task 45.21). services/sentry.ts loads this module as its
// own chunk only when a DSN is set; a dynamic import of '@sentry/react' itself keeps the whole module namespace, so the
// bundler could not drop what is never started - Session Replay, the feedback widget, the canvas recorder. Add a name
// here before services/sentry.ts uses it.

export {browserTracingIntegration, captureException, init} from '@sentry/react';
