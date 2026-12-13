// --- FILE: frontend/src/components/ui/WindowErrorBoundary.tsx ---
// Safety guard of a window loaded on demand (task 39.69): sign-in, Google sign-up, new terms, problem report. Such a
// window stands outside the page's PageErrorBoundary, so a chunk that failed to download (a poor mobile network, the
// automatic reload onto a new release already spent within staleBundle.RELOAD_GUARD_MS) used to take the whole client
// down to a blank page. Here it becomes a small window with "Try again" (the parent loads the chunk anew, see
// lazyWindow.tsx) and "Close"; the rest of the page keeps working. The error is handled like a page's
// (services/renderErrors.ts). Texts: common.windowLoadFailed*, common.retry, common.close.

import {Component} from 'react';
import type {ErrorInfo, ReactNode} from 'react';
import {useI18n} from '../../i18n';
import {handleRenderError} from '../../services/renderErrors';
import {Modal} from './Modal';
import {Button} from './Button';

interface Props {
    /** Loads the window anew (a fresh import of its chunk). */
    onRetry: () => void;
    /** Closes the window the way the window itself would; without it "Close" only hides this message. */
    onClose?: () => void;
    children: ReactNode;
}

interface State {
    failed: boolean;
    dismissed: boolean;
}

/** The message in place of a window that could not load. */
function WindowFailed({onRetry, onClose}: {onRetry: () => void; onClose: () => void}) {
    const {t} = useI18n();
    return (
        <Modal open onClose={onClose} title={t('common.windowLoadFailed')} testId="window-error">
            <p className="text-boxwood/85">{t('common.windowLoadFailedHint')}</p>
            <div className="mt-4 flex justify-end gap-2">
                <Button variant="secondary" onClick={onClose} data-testid="window-error-dismiss">{t('common.close')}</Button>
                <Button onClick={onRetry} data-testid="window-error-retry">{t('common.retry')}</Button>
            </div>
        </Modal>
    );
}

/** Class component: catching rendering errors of descendants in React is possible only this way. */
export class WindowErrorBoundary extends Component<Props, State> {
    state: State = {failed: false, dismissed: false};

    static getDerivedStateFromError(): Partial<State> {
        return {failed: true};
    }

    componentDidCatch(error: Error, info: ErrorInfo) {
        handleRenderError('window error', error, info.componentStack);
    }

    private retry = () => {
        this.props.onRetry();
        this.setState({failed: false});
    };

    private close = () => {
        if (this.props.onClose) this.props.onClose();
        else this.setState({dismissed: true});
    };

    render() {
        if (this.state.dismissed) return null;
        return this.state.failed ? <WindowFailed onRetry={this.retry} onClose={this.close}/> : this.props.children;
    }
}
