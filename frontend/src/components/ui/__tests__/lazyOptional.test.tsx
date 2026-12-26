// --- FILE: frontend/src/components/ui/__tests__/lazyOptional.test.tsx ---
// An optional block loaded on demand (task 48.10, the "Club coach" cards after a game): nothing while its chunk downloads,
// then the block; a chunk that fails to download leaves nothing in its place and the page around it stays - no error
// screen, no failure window - while the failure is still reported (renderErrors); an import that gives no module (Vite's
// preload helper if a listener prevents its error; none does since task 39.176) shows nothing and reports nothing; an
// error in the block's own code goes up to the page's error boundary as before; the next mount asks for the chunk anew.

import {Component} from 'react';
import type {ReactNode} from 'react';
import {act, cleanup, render, screen, waitFor} from '@testing-library/react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {lazyOptional} from '../lazyOptional';

const handleRenderError = vi.fn();
vi.mock('../../../services/renderErrors', () => ({handleRenderError: (...args: unknown[]) => handleRenderError(...args)}));

function Greeting({name}: {name: string}) {
    return <div data-testid="greeting">hello {name}</div>;
}

const CHUNK_FAILED = () => new TypeError('Failed to fetch dynamically imported module: /assets/Greeting.js');

type GreetingModule = {Greeting: typeof Greeting};
const pickGreeting = (module: GreetingModule) => module.Greeting;

/** A loader that fails the first `failures` times (a dropped network), then gives the block's module. */
function flakyLoader(failures: number) {
    let calls = 0;
    return vi.fn((): Promise<GreetingModule> => {
        calls += 1;
        return calls <= failures ? Promise.reject(CHUNK_FAILED()) : Promise.resolve({Greeting});
    });
}

/** The page's own boundary, standing in for PageErrorBoundary. */
class PageBoundary extends Component<{children: ReactNode}, {failed: boolean}> {
    state = {failed: false};

    static getDerivedStateFromError() {
        return {failed: true};
    }

    render() {
        return this.state.failed ? <p data-testid="page-error">the page failed</p> : this.props.children;
    }
}

function Page({children}: {children: ReactNode}) {
    return <PageBoundary><p data-testid="page">the page</p>{children}</PageBoundary>;
}

describe('lazyOptional: an optional block in a chunk of its own (task 48.10)', () => {
    beforeEach(() => {
        handleRenderError.mockClear();
        vi.spyOn(console, 'error').mockImplementation(() => undefined);
    });

    afterEach(() => {
        cleanup();
        vi.restoreAllMocks();
    });

    it('shows nothing while its chunk downloads, then the block', async () => {
        let give: (module: GreetingModule) => void = () => undefined;
        const Block = lazyOptional(() => new Promise<GreetingModule>((resolve) => {
            give = resolve;
        }), pickGreeting);
        render(<Page><Block name="Ann"/></Page>);
        expect(screen.getByTestId('page')).toBeInTheDocument();
        expect(screen.queryByTestId('greeting')).toBeNull();
        await act(async () => give({Greeting}));
        expect(screen.getByTestId('greeting')).toHaveTextContent('hello Ann');
    });

    it('a chunk that fails to download: nothing in its place, the page stays, the failure is reported', async () => {
        const Block = lazyOptional(flakyLoader(1), pickGreeting);
        render(<Page><Block name="Ann"/></Page>);
        await waitFor(() => expect(handleRenderError).toHaveBeenCalledWith(
            'optional block', expect.any(TypeError), expect.anything()));
        expect(screen.getByTestId('page')).toBeInTheDocument();
        expect(screen.queryByTestId('page-error')).toBeNull();
        expect(screen.queryByTestId('window-error')).toBeNull();
        expect(screen.queryByTestId('greeting')).toBeNull();
    });

    it('an import that gives no module (a reload onto a new release has started): nothing, no error screen, no report', async () => {
        // Vite's preload helper resolves a failed import with undefined if a listener prevents its error (none does now).
        // The import settles inside act, so React has rendered what follows from it before the checks.
        let give: (module: GreetingModule) => void = () => undefined;
        const Block = lazyOptional(() => new Promise<GreetingModule>((resolve) => {
            give = resolve;
        }), pickGreeting);
        render(<Page><Block name="Ann"/></Page>);
        await act(async () => give(undefined as unknown as GreetingModule));
        expect(screen.getByTestId('page')).toBeInTheDocument();
        expect(screen.queryByTestId('page-error')).toBeNull();
        expect(screen.queryByTestId('greeting')).toBeNull();
        expect(handleRenderError).not.toHaveBeenCalled();
    });

    it('an error in the block\'s own code goes up to the page\'s boundary, as when the block was part of the page', async () => {
        function Broken(_props: {name: string}): never {
            throw new Error('bad state in the block');
        }
        const Block = lazyOptional(() => Promise.resolve({Broken}), (module) => module.Broken);
        render(<Page><Block name="Ann"/></Page>);
        expect(await screen.findByTestId('page-error')).toBeInTheDocument();
        // The page's boundary reports it; the block's own does not report it a second time.
        expect(handleRenderError).not.toHaveBeenCalled();
    });

    it('the next mount asks for the chunk anew', async () => {
        const load = flakyLoader(1);
        const Block = lazyOptional(load, pickGreeting);
        const first = render(<Page><Block name="Ann"/></Page>);
        await waitFor(() => expect(handleRenderError).toHaveBeenCalledTimes(1));
        first.unmount();
        render(<Page><Block name="Ann"/></Page>);
        expect(await screen.findByTestId('greeting')).toHaveTextContent('hello Ann');
        expect(load).toHaveBeenCalledTimes(2);
    });
});
