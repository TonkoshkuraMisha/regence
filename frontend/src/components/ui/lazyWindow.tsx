// --- FILE: frontend/src/components/ui/lazyWindow.tsx ---
// A window that is not needed for the first page is a separate chunk (task 48.10), downloaded when it opens. lazyWindow
// wraps React.lazy so that a failed download is not fatal (task 39.69): the window renders under WindowErrorBoundary, and
// "Try again" makes a new lazy component, so the chunk is requested again (React.lazy keeps a failed load for good).
// closeProp names the window's own close callback, used by "Close" of the failure message.

import {lazy, Suspense, useState} from 'react';
import type {ComponentType} from 'react';
import {WindowErrorBoundary} from './WindowErrorBoundary';

/** A window component loaded on demand, with a retry on a failed load. */
export function lazyWindow<P extends object>(
    load: () => Promise<{default: ComponentType<P>}>,
    closeProp?: keyof P,
): ComponentType<P> {
    function LazyWindow(props: P) {
        const [Window, setWindow] = useState(() => lazy(load));
        const close = closeProp ? (props[closeProp] as unknown as (() => void) | undefined) : undefined;
        return (
            <WindowErrorBoundary onRetry={() => setWindow(() => lazy(load))} onClose={close}>
                <Suspense fallback={null}>
                    <Window {...props}/>
                </Suspense>
            </WindowErrorBoundary>
        );
    }
    return LazyWindow;
}
