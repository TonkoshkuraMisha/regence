// Esc on the page (task 48.13, step 47): the latest handler runs on Escape only, nothing while inactive, and the listener
// goes away on unmount.

import {renderHook} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {useEscapeKey} from '../useEscapeKey';

const press = (key: string) => window.dispatchEvent(new KeyboardEvent('keydown', {key}));

describe('useEscapeKey', () => {
    it('calls the latest handler on Escape and ignores other keys', () => {
        const first = vi.fn();
        const second = vi.fn();
        const {rerender} = renderHook(({fn}) => useEscapeKey(fn), {initialProps: {fn: first}});
        press('Enter');
        expect(first).not.toHaveBeenCalled();
        rerender({fn: second});
        press('Escape');
        expect(first).not.toHaveBeenCalled();
        expect(second).toHaveBeenCalledTimes(1);
    });

    it('does nothing while inactive and after unmount', () => {
        const fn = vi.fn();
        const {rerender, unmount} = renderHook(({active}) => useEscapeKey(fn, active), {initialProps: {active: false}});
        press('Escape');
        expect(fn).not.toHaveBeenCalled();
        rerender({active: true});
        press('Escape');
        expect(fn).toHaveBeenCalledTimes(1);
        unmount();
        press('Escape');
        expect(fn).toHaveBeenCalledTimes(1);
    });
});
