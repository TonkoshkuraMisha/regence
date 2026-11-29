// Free-board position tools (SandboxTools): a position from FEN (success, error, empty input) and the reset button.

import {fireEvent, render, screen} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {SandboxTools} from '../SandboxTools';
import {makeI18n} from '../../../i18n';

const {t} = makeI18n('en');
const button = (name: string) => screen.getByRole('button', {name: new RegExp(name)});

describe('SandboxTools', () => {
    it('without moves reset is unavailable, with a custom position it is available and calls the handler', () => {
        const onReset = vi.fn();
        const {rerender} = render(<SandboxTools historyLength={0} hasCustomPosition={false} onLoadFen={vi.fn()} onReset={onReset}/>);
        expect(button(t('controls.resetBoard'))).toBeDisabled();
        rerender(<SandboxTools historyLength={0} hasCustomPosition onLoadFen={vi.fn()} onReset={onReset}/>);
        fireEvent.click(button(t('controls.resetBoard')));
        expect(onReset).toHaveBeenCalled();
    });

    it('a position from FEN: the error is shown, success clears the field, empty input is ignored', () => {
        const onLoadFen = vi.fn()
            .mockReturnValueOnce('Invalid position')
            .mockReturnValueOnce(null);
        render(<SandboxTools historyLength={0} hasCustomPosition={false} onLoadFen={onLoadFen} onReset={vi.fn()}/>);
        const input = screen.getByLabelText(t('controls.fenLabel'));
        const form = input.closest('form')!;
        fireEvent.submit(form);
        expect(onLoadFen).not.toHaveBeenCalled();
        expect(button(t('controls.setPosition'))).toBeDisabled();

        fireEvent.change(input, {target: {value: 'bad fen'}});
        fireEvent.submit(form);
        expect(screen.getByRole('alert')).toHaveTextContent('Invalid position');
        fireEvent.change(input, {target: {value: '8/8/8/8/8/8/8/K6k w - - 0 1'}});
        expect(screen.queryByRole('alert')).toBeNull();
        fireEvent.submit(form);
        expect(input).toHaveValue('');
        expect(onLoadFen).toHaveBeenCalledTimes(2);
    });
});
