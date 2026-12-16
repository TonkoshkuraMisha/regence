// The game chat's block icon (task 46.8): a player blocks the opponent from the chat - the same question and the same
// /messages/block call as the profile - and the panel then says the chat is closed and stops offering the input.
// Spectators and one's own messages get no icon; saying "no" to the question changes nothing.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {beforeEach, describe, expect, it, vi} from 'vitest';
import {GameChatPanel} from '../GameChatPanel';
import type {ChatMessageItem} from '../types';

const confirmAction = vi.hoisted(() => vi.fn());
const block = vi.hoisted(() => vi.fn());
vi.mock('../../../services/confirm', () => ({confirmAction}));
vi.mock('../../../services/messages', () => ({messagesApi: {block}}));

const messages: ChatMessageItem[] = [
    {sender: 'alice', text: 'hi', timestamp: 1},
    {sender: 'bob', text: 'rude words', timestamp: 2},
];

function renderPanel(isSpectator = false) {
    render(<GameChatPanel messages={messages} chatInput="" onChatInputChange={vi.fn()} onSendMessage={vi.fn()}
                          onSendPreset={vi.fn()} isSpectator={isSpectator} onLeaveSpectate={vi.fn()} myName="alice"/>);
}

beforeEach(() => {
    confirmAction.mockReset();
    block.mockReset().mockResolvedValue({});
});

describe('GameChatPanel: block the opponent (task 46.8)', () => {
    it('the icon is on the opponent\'s message only; blocking asks, blocks and closes the chat', async () => {
        confirmAction.mockResolvedValue(true);
        renderPanel();
        const icons = screen.getAllByTestId('block-player');
        expect(icons).toHaveLength(1);
        expect(icons[0]).toHaveAccessibleName('Block bob');
        await act(async () => fireEvent.click(icons[0]));
        expect(confirmAction).toHaveBeenCalledWith('Block bob? They will not be able to write to you.');
        expect(block).toHaveBeenCalledWith('bob');
        expect(screen.getByTestId('chat-blocked')).toHaveTextContent('You blocked bob. The chat between you is closed.');
        expect(screen.queryByPlaceholderText('Write a message…')).toBeNull();
        expect(screen.queryByTestId('block-player')).toBeNull();
    });

    it('saying no keeps the chat as it was', async () => {
        confirmAction.mockResolvedValue(false);
        renderPanel();
        await act(async () => fireEvent.click(screen.getByTestId('block-player')));
        expect(block).not.toHaveBeenCalled();
        expect(screen.queryByTestId('chat-blocked')).toBeNull();
        expect(screen.getByPlaceholderText('Write a message…')).toBeInTheDocument();
    });

    it('a block in one game does not close the chat of the next game (cold audit 16.12)', async () => {
        // The board keeps the panel mounted when a new game replaces the old one (a match found, a challenge accepted).
        confirmAction.mockResolvedValue(true);
        const panel = (gameId: number) => (
            <GameChatPanel messages={messages} chatInput="" onChatInputChange={vi.fn()} onSendMessage={vi.fn()}
                           onSendPreset={vi.fn()} isSpectator={false} onLeaveSpectate={vi.fn()} myName="alice"
                           gameId={gameId}/>);
        const {rerender} = render(panel(1));
        await act(async () => fireEvent.click(screen.getByTestId('block-player')));
        expect(screen.getByTestId('chat-blocked')).toBeInTheDocument();
        rerender(panel(2));
        expect(screen.queryByTestId('chat-blocked')).toBeNull();
        expect(screen.getByPlaceholderText('Write a message…')).toBeInTheDocument();
    });

    it('a spectator gets no block icon', () => {
        renderPanel(true);
        expect(screen.queryByTestId('block-player')).toBeNull();
    });
});
