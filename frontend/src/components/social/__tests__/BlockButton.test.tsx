// The shared block icon (task 46.8) next to someone's post or comment: one question, one /messages/block call, then
// "Blocked" in its place; a refusal from the server is shown as a failure, not swallowed, and the icon stays.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {beforeEach, describe, expect, it, vi} from 'vitest';
import {BlockButton} from '../BlockButton';

const confirmAction = vi.hoisted(() => vi.fn());
const block = vi.hoisted(() => vi.fn());
const failure = vi.hoisted(() => vi.fn());
vi.mock('../../../services/confirm', () => ({confirmAction}));
vi.mock('../../../services/messages', () => ({messagesApi: {block}}));
vi.mock('../../../services/failures', () => ({showFailure: () => failure}));

beforeEach(() => {
    confirmAction.mockReset().mockResolvedValue(true);
    block.mockReset();
    failure.mockReset();
});

describe('BlockButton', () => {
    it('blocks after the question and then says "Blocked"', async () => {
        block.mockResolvedValue({});
        const onBlocked = vi.fn();
        render(<BlockButton username="carol" onBlocked={onBlocked}/>);
        await act(async () => fireEvent.click(screen.getByRole('button', {name: 'Block carol'})));
        expect(block).toHaveBeenCalledWith('carol');
        expect(onBlocked).toHaveBeenCalledWith('carol');
        expect(screen.getByTestId('block-done')).toHaveTextContent('Blocked');
    });

    it('a refused block is reported and the icon stays', async () => {
        block.mockRejectedValue(new Error('cannot_block_self'));
        render(<BlockButton username="carol"/>);
        await act(async () => fireEvent.click(screen.getByTestId('block-player')));
        expect(failure).toHaveBeenCalled();
        expect(screen.getByTestId('block-player')).toBeInTheDocument();
    });
});
