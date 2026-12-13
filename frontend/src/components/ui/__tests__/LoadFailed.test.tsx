// --- FILE: frontend/src/components/ui/__tests__/LoadFailed.test.tsx ---
// "Could not load" with "Try again" (task 48.12): the text of the failure (the server's code text, or "no connection"
// for a dropped network) and a button that asks again.

import {fireEvent, render, renderHook, screen, act} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {translate, uiMessage} from '../../../i18n';
import {LoadFailed, loadFailure, useRetry} from '../LoadFailed';

describe('LoadFailed', () => {
    it('shows the failure and "Try again" calls back', () => {
        const retry = vi.fn();
        render(<LoadFailed error={uiMessage('common.noConnection')} onRetry={retry} testId="x"/>);
        expect(screen.getByRole('alert')).toHaveTextContent(translate('en', 'common.noConnection'));
        fireEvent.click(screen.getByTestId('x-retry'));
        expect(retry).toHaveBeenCalledTimes(1);
    });

    it('a dropped network reads as "no connection"', () => {
        expect(loadFailure(new TypeError('Failed to fetch'))).toEqual(uiMessage('common.noConnection'));
    });

    it('useRetry gives a new attempt number on every retry', () => {
        const {result} = renderHook(() => useRetry());
        expect(result.current[0]).toBe(0);
        act(() => result.current[1]());
        act(() => result.current[1]());
        expect(result.current[0]).toBe(2);
    });
});
