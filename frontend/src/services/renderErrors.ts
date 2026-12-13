// --- FILE: frontend/src/services/renderErrors.ts ---
// What an error boundary does with a caught rendering error (PageErrorBoundary for a page, WindowErrorBoundary for a
// window loaded on demand): a part of the client removed by a release (services/staleBundle.ts) reloads the page onto the
// new release once; the error goes to the console, Sentry (captureRenderError) and the server's client log
// (reportClientError, kind "render"), so a chunk that is really missing is seen in the log.

import {isStaleChunkError, reloadForNewRelease} from './staleBundle';
import {reportClientError} from './clientErrors';
import {captureRenderError} from './sentry';

/** Handles a rendering error a boundary caught; label names the boundary in the console. */
export function handleRenderError(label: string, error: Error, componentStack?: string | null): void {
    if (isStaleChunkError(error)) reloadForNewRelease();
    console.error(label, error, componentStack);
    captureRenderError(error, componentStack);
    void reportClientError('render', error.message, `${error.stack ?? ''}\n${componentStack ?? ''}`);
}
