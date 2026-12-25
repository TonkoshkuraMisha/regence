// --- FILE: frontend/src/components/ui/lazyOptional.tsx ---
// An optional block of a page that is a chunk of its own (task 48.10), such as the "Club coach" cards after a game: the
// page works without it. A window that cannot be downloaded becomes a message with "Try again" (lazyWindow.tsx); an
// optional block that cannot be downloaded never puts the error screen in place of the page. Its failure is handled like
// any rendering error (renderErrors.ts: one reload onto a new release when one is due, the console, Sentry and the
// server's client log), so a chunk that is really missing is seen; where the page stays, the block is simply not there,
// as when its own request fails. Vite's preload helper resolves a failed import with no module at all if a listener
// prevents its error; nothing in the client does since task 39.176 (services/staleBundle.ts), but such an import still
// costs only the block: it shows nothing and reports nothing more. An error inside the block's own code is not hidden:
// it goes up to the page's error boundary, as it did when the block was part of the page. Each mount asks for the chunk
// anew (React.lazy keeps a failed load for good).

import {Component, lazy, Suspense, useState} from 'react';
import type {ComponentType, ErrorInfo, ReactNode} from 'react';
import {handleRenderError} from '../../services/renderErrors';
import {isStaleChunkError} from '../../services/staleBundle';

interface BoundaryProps {
    children: ReactNode;
}

interface BoundaryState {
    /** What the block threw, once it did. */
    error: Error | null;
}

/** Shows nothing in place of a block whose chunk did not download; passes any other error up. */
class OptionalBlockBoundary extends Component<BoundaryProps, BoundaryState> {
    state: BoundaryState = {error: null};

    static getDerivedStateFromError(error: Error): BoundaryState {
        return {error};
    }

    componentDidCatch(error: Error, info: ErrorInfo) {
        // Any other error is reported by the page's boundary it goes up to.
        if (isStaleChunkError(error)) handleRenderError('optional block', error, info.componentStack);
    }

    render() {
        const {error} = this.state;
        if (error === null) return this.props.children;
        if (isStaleChunkError(error)) return null;
        throw error;
    }
}

/** What stands in for a block whose import gave no module (a listener prevented Vite's error; see the file header). */
function Nothing() {
    return null;
}

/**
 * An optional block loaded on demand: nothing while its chunk downloads, nothing if the download fails. `load` imports the
 * chunk, `pick` takes the block's component from the module.
 */
export function lazyOptional<M, P extends object>(
    load: () => Promise<M>,
    pick: (module: M) => ComponentType<P>,
): ComponentType<P> {
    const loadBlock = () => load().then((module: M | undefined) => ({default: module === undefined ? Nothing : pick(module)}));
    function LazyOptional(props: P) {
        const [Block] = useState(() => lazy(loadBlock));
        return (
            <OptionalBlockBoundary>
                <Suspense fallback={null}>
                    <Block {...props}/>
                </Suspense>
            </OptionalBlockBoundary>
        );
    }
    return LazyOptional;
}
