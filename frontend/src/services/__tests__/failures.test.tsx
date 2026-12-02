// The shared failure notice (task 36.8): showFailure shows the server's code text or the fallback, the same text is
// not repeated within a few seconds, a notice leaves by itself; quietFailure only logs, with its context.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {FailureToasts} from '../../components/ui/FailureToasts';
import {FAILURE_SHOW_MS, getFailures, quietFailure, resetFailures, showFailure} from '../failures';
import {UiError} from '../apiErrors';

beforeEach(() => {
    vi.useFakeTimers();
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    resetFailures();
});

afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
});

describe('failures', () => {
    it('shows the fallback text, once for a repeat, and the server code text; the notice leaves by itself', () => {
        render(<FailureToasts/>);
        act(() => {
            showFailure()(new Error('offline'));
            showFailure()(new Error('offline again'));
        });
        expect(screen.getAllByTestId('failure-toast')).toHaveLength(1);
        expect(screen.getByTestId('failure-toast')).toHaveTextContent('That did not work — please try again');
        act(() => {
            showFailure()(new UiError({key: 'serverErrors.too_many_feedback', params: {retry_after: 30}}));
        });
        expect(screen.getAllByTestId('failure-toast')[1]).toHaveTextContent('Too many messages');
        act(() => {
            vi.advanceTimersByTime(FAILURE_SHOW_MS);
        });
        expect(screen.queryByTestId('failure-toast')).not.toBeInTheDocument();
    });

    it('closes on its button', () => {
        render(<FailureToasts/>);
        act(() => {
            showFailure('common.networkError')(new Error('x'));
        });
        fireEvent.click(screen.getByRole('button', {name: 'Close'}));
        expect(getFailures()).toEqual([]);
    });

    it('quietFailure logs with its context and shows nothing', () => {
        expect(quietFailure('week summary')(new Error('x'))).toBeNull();
        expect(console.warn).toHaveBeenCalledWith('Optional request failed (week summary):', expect.any(Error));
        expect(getFailures()).toEqual([]);
    });
});
