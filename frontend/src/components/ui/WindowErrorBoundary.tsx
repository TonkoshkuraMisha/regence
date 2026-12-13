// --- FILE: frontend/src/components/ui/WindowErrorBoundary.tsx ---
// Safety guard of a window loaded on demand (task 39.69): sign-in, Google sign-up, new terms, problem report. Such a
// window stands outside the page's PageErrorBoundary, so a chunk that failed to download (a poor mobile network, the
// automatic reload onto a new release already spent within staleBundle.RELOAD_GUARD_MS) used to take the whole client
// down to a blank page. Here it becomes a small window; the rest of the page keeps working. The error is handled like a
// page's (services/renderErrors.ts). What the window offers depends on the error (cold audit 13.12, task 39.78):
// - a chunk that did not download (staleBundle.isStaleChunkError): the network hint and "Try again" (the parent loads the
//   chunk anew, see lazyWindow.tsx);
// - an error inside the window's own code: a plain failure message - a retry would run the same cached code again;
// - a window without its own close (the new-terms consent, which must be answered) has no "Close": hiding it would let
//   the player past the consent until the next reload. It always offers "Try again", its only way forward.
// Texts: common.windowLoadFailed*, common.windowFailed*, common.retry, common.close.

import {Component} from 'react';
import type {ErrorInfo, ReactNode} from 'react';
import {useI18n} from '../../i18n';
import {handleRenderError} from '../../services/renderErrors';
import {isStaleChunkError} from '../../services/staleBundle';
import {Modal} from './Modal';
import {Button} from './Button';

interface Props {
    /** Loads the window anew (a fresh import of its chunk). */
    onRetry: () => void;
    /** Closes the window the way the window itself would; without it the window is mandatory and has no "Close". */
    onClose?: () => void;
    children: ReactNode;
}

interface State {
    failed: boolean;
    /** The window's chunk did not download (a network matter), as opposed to an error in its code. */
    chunk: boolean;
}

/** The message in place of a window that could not load or broke. */
function WindowFailed({chunk, onRetry, onClose}: {chunk: boolean; onRetry: () => void; onClose?: () => void}) {
    const {t} = useI18n();
    const retry = chunk || !onClose;
    const hint = chunk ? 'common.windowLoadFailedHint' : onClose ? 'common.windowFailedHint' : 'common.windowFailedRetryHint';
    return (
        <Modal open onClose={onClose} title={t(chunk ? 'common.windowLoadFailed' : 'common.windowFailed')}
               testId="window-error">
            <p className="text-boxwood/85">{t(hint)}</p>
            <div className="mt-4 flex justify-end gap-2">
                {onClose && <Button variant={retry ? 'secondary' : 'primary'} onClick={onClose}
                                    data-testid="window-error-dismiss">{t('common.close')}</Button>}
                {retry && <Button onClick={onRetry} data-testid="window-error-retry">{t('common.retry')}</Button>}
            </div>
        </Modal>
    );
}

/** Class component: catching rendering errors of descendants in React is possible only this way. */
export class WindowErrorBoundary extends Component<Props, State> {
    state: State = {failed: false, chunk: false};

    static getDerivedStateFromError(error: unknown): Partial<State> {
        return {failed: true, chunk: isStaleChunkError(error)};
    }

    componentDidCatch(error: Error, info: ErrorInfo) {
        handleRenderError('window error', error, info.componentStack);
    }

    private retry = () => {
        this.props.onRetry();
        this.setState({failed: false});
    };

    render() {
        return this.state.failed
            ? <WindowFailed chunk={this.state.chunk} onRetry={this.retry} onClose={this.props.onClose}/>
            : this.props.children;
    }
}
