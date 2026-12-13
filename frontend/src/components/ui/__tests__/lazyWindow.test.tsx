// --- FILE: frontend/src/components/ui/__tests__/lazyWindow.test.tsx ---
// A window loaded on demand whose chunk fails to download (task 39.69): a message with "Try again" and "Close" in its
// place, the rest of the page stays; "Try again" requests the chunk anew and shows the window; "Close" calls the window's
// own close callback, or only hides the message when the window has none. The error is reported (renderErrors).

import {act, cleanup, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {lazyWindow} from '../lazyWindow';

const handleRenderError = vi.fn();
vi.mock('../../../services/renderErrors', () => ({handleRenderError: (...args: unknown[]) => handleRenderError(...args)}));

function Greeting({name, onClose}: {name: string; onClose?: () => void}) {
    return <div data-testid="greeting" onClick={onClose}>hello {name}</div>;
}

/** A loader that fails the first `failures` times (a dropped network), then gives the window. */
function flakyLoader(failures: number) {
    let calls = 0;
    const load = vi.fn(() => {
        calls += 1;
        return calls <= failures
            ? Promise.reject(new TypeError('Failed to fetch dynamically imported module: /assets/Greeting.js'))
            : Promise.resolve({default: Greeting});
    });
    return load;
}

describe('lazyWindow: a window whose chunk failed to load (task 39.69)', () => {
    beforeEach(() => {
        handleRenderError.mockClear();
        vi.spyOn(console, 'error').mockImplementation(() => undefined);
    });

    afterEach(() => {
        cleanup();
        vi.restoreAllMocks();
    });

    it('shows a message with "Try again" in its place, keeps the page, and a retry loads the window', async () => {
        const load = flakyLoader(1);
        const Window = lazyWindow(load, 'onClose');
        render(<div><p data-testid="page">the page</p><Window name="Ann" onClose={() => undefined}/></div>);
        expect(await screen.findByTestId('window-error')).toBeInTheDocument();
        expect(screen.getByTestId('page')).toBeInTheDocument();
        expect(screen.getByText('This window could not open')).toBeInTheDocument();
        expect(handleRenderError).toHaveBeenCalledWith('window error', expect.any(TypeError), expect.anything());

        await act(async () => {
            fireEvent.click(screen.getByTestId('window-error-retry'));
        });
        expect(await screen.findByTestId('greeting')).toHaveTextContent('hello Ann');
        expect(load).toHaveBeenCalledTimes(2);
        expect(screen.queryByTestId('window-error')).toBeNull();
    });

    it('"Close" calls the window\'s own close callback', async () => {
        const onClose = vi.fn();
        const Window = lazyWindow(flakyLoader(1), 'onClose');
        render(<Window name="Ann" onClose={onClose}/>);
        fireEvent.click(await screen.findByTestId('window-error-dismiss'));
        expect(onClose).toHaveBeenCalledTimes(1);
    });

    it('a window without a close callback: "Close" hides the message only', async () => {
        const Window = lazyWindow(flakyLoader(1));
        render(<div><p data-testid="page">the page</p><Window name="Ann"/></div>);
        fireEvent.click(await screen.findByTestId('window-error-dismiss'));
        expect(screen.queryByTestId('window-error')).toBeNull();
        expect(screen.getByTestId('page')).toBeInTheDocument();
    });

    it('a window that loads normally shows at once, loaded once', async () => {
        const load = flakyLoader(0);
        const Window = lazyWindow(load, 'onClose');
        render(<Window name="Bob"/>);
        expect(await screen.findByTestId('greeting')).toHaveTextContent('hello Bob');
        expect(load).toHaveBeenCalledTimes(1);
    });
});
