// --- FILE: frontend/src/components/ui/__tests__/ConfirmHost.test.tsx ---
// The client's own confirmation window (task 48.9): confirmAction resolves from it, not from window.confirm - confirm
// gives true, Cancel, Esc and the cross give false, two questions are answered in turn, and without the window on the
// page (a component tested alone) the browser's window is the fallback.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {confirmAction} from '../../../services/confirm';
import {ConfirmHost} from '../ConfirmHost';

afterEach(() => {
    vi.restoreAllMocks();
});

async function ask(message: string): Promise<{answer: () => Promise<boolean>}> {
    let pending!: Promise<boolean>;
    await act(async () => {
        pending = confirmAction(message);
    });
    return {answer: () => pending};
}

describe('ConfirmHost', () => {
    it('shows the question in our window and confirming answers true; window.confirm is never called', async () => {
        const browser = vi.spyOn(window, 'confirm');
        render(<ConfirmHost/>);
        const question = await ask('Resign the game?');
        expect(screen.getByTestId('confirm-dialog')).toBeInTheDocument();
        expect(screen.getByTestId('confirm-message')).toHaveTextContent('Resign the game?');
        await act(async () => fireEvent.click(screen.getByTestId('confirm-ok')));
        await expect(question.answer()).resolves.toBe(true);
        expect(screen.queryByTestId('confirm-dialog')).toBeNull();
        expect(browser).not.toHaveBeenCalled();
    });

    it.each([
        ['Cancel', () => fireEvent.click(screen.getByTestId('confirm-cancel'))],
        ['Esc', () => fireEvent.keyDown(window, {key: 'Escape'})],
        ['the cross', () => fireEvent.click(screen.getByTestId('confirm-dialog-close'))],
    ])('%s answers false', async (_how, close) => {
        render(<ConfirmHost/>);
        const question = await ask('Delete the post?');
        await act(async () => close());
        await expect(question.answer()).resolves.toBe(false);
        expect(screen.queryByTestId('confirm-dialog')).toBeNull();
    });

    it('two questions are answered in turn', async () => {
        render(<ConfirmHost/>);
        const first = await ask('First?');
        const second = await ask('Second?');
        expect(screen.getByTestId('confirm-message')).toHaveTextContent('First?');
        await act(async () => fireEvent.click(screen.getByTestId('confirm-cancel')));
        expect(screen.getByTestId('confirm-message')).toHaveTextContent('Second?');
        await act(async () => fireEvent.click(screen.getByTestId('confirm-ok')));
        await expect(first.answer()).resolves.toBe(false);
        await expect(second.answer()).resolves.toBe(true);
    });

    it('without the window on the page the browser window answers (a component tested alone)', async () => {
        const {unmount} = render(<ConfirmHost/>);
        unmount();
        vi.spyOn(window, 'confirm').mockReturnValue(true);
        await expect(confirmAction('Withdraw?')).resolves.toBe(true);
        expect(window.confirm).toHaveBeenCalledWith('Withdraw?');
    });
});
