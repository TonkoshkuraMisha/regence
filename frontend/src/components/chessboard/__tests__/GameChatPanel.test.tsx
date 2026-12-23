// Game chat panel: kid mode (task 23.1) - only quick phrases, free text from others is not shown and cannot be typed;
// the height and scrolling of task 44.3 - the feed fills the side column with the Chat tab open and follows new messages.

import {fireEvent, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {GameChatPanel, STICK_TO_BOTTOM_PX} from '../GameChatPanel';
import type {ChatMessageItem} from '../types';
import {setKidModeOn} from '../../../services/kidMode';
import {answerPresence, forgetPresence} from '../../../test/presence';

const messages: ChatMessageItem[] = [
    {sender: 'bob', text: 'hello there', timestamp: 1},
    {sender: 'bob', text: '', preset: 'good_luck', timestamp: 2},
];

function renderPanel() {
    render(<GameChatPanel messages={messages} chatInput="" onChatInputChange={vi.fn()} onSendMessage={vi.fn()}
                          onSendPreset={vi.fn()} isSpectator={false} onLeaveSpectate={vi.fn()} myName="alice"/>);
}

afterEach(() => setKidModeOn(false));

describe('GameChatPanel: kid mode', () => {
    it('an adult sees free text and the input', () => {
        renderPanel();
        expect(screen.getByText('hello there')).toBeInTheDocument();
        expect(screen.getByPlaceholderText('Write a message…')).toBeInTheDocument();
    });

    it('a kid sees only quick phrases and a note instead of the input', () => {
        setKidModeOn(true);
        renderPanel();
        expect(screen.queryByText('hello there')).toBeNull();
        expect(screen.getAllByText('👋 Good luck!').length).toBeGreaterThan(0);
        expect(screen.queryByPlaceholderText('Write a message…')).toBeNull();
        expect(screen.getByTestId('chat-kid-mode')).toHaveTextContent('Kid mode: quick phrases only.');
    });
});

describe('GameChatPanel: height and scrolling (task 44.3)', () => {
    const many = (n: number): ChatMessageItem[] =>
        Array.from({length: n}, (_, i) => ({sender: 'bob', text: `line ${i}`, timestamp: i}));

    const panel = (list: ChatMessageItem[], fill: boolean) => (
        <GameChatPanel messages={list} chatInput="" onChatInputChange={vi.fn()} onSendMessage={vi.fn()}
                       onSendPreset={vi.fn()} isSpectator={false} onLeaveSpectate={vi.fn()} myName="alice" fill={fill}/>
    );

    /** jsdom has no layout: give the feed a fixed viewport and a content height that grows with the messages. */
    function layout(feed: HTMLElement, viewport = 100) {
        Object.defineProperty(feed, 'clientHeight', {configurable: true, get: () => viewport});
        Object.defineProperty(feed, 'scrollHeight', {configurable: true, get: () => feed.querySelectorAll('.leading-snug').length * 20});
    }

    it('with fill the panel and its feed grow into the column on a wide screen; without it the feed stays compact', () => {
        const {rerender} = render(panel(messages, true));
        expect(screen.getByTestId('game-chat-panel').className).toContain('xl:flex-1');
        expect(screen.getByTestId('game-chat-feed').className).toContain('xl:flex-1');
        rerender(panel(messages, false));
        expect(screen.getByTestId('game-chat-panel').className).not.toContain('xl:flex-1');
        expect(screen.getByTestId('game-chat-feed').className).toMatch(/(^| )h-16( |$)/);
    });

    it('a new message scrolls to the bottom while the reader is there', () => {
        const {rerender} = render(panel(many(10), true));
        const feed = screen.getByTestId('game-chat-feed');
        layout(feed);
        rerender(panel(many(11), true));
        expect(feed.scrollTop).toBe(220);
    });

    it('a reader scrolled up to older messages is not pulled down', () => {
        const {rerender} = render(panel(many(10), true));
        const feed = screen.getByTestId('game-chat-feed');
        layout(feed);
        feed.scrollTop = 10;                                      // 200 - 10 - 100 = 90 px from the bottom
        fireEvent.scroll(feed);
        rerender(panel(many(11), true));
        expect(feed.scrollTop).toBe(10);
        feed.scrollTop = 220 - 100 - STICK_TO_BOTTOM_PX;           // back within the sticky distance
        fireEvent.scroll(feed);
        rerender(panel(many(12), true));
        expect(feed.scrollTop).toBe(240);
    });
});

describe('GameChatPanel: emoji and the send button in the wide chat (task 44.3, the owner request of 08.12)', () => {
    const panel = (props: {fill: boolean; chatInput?: string; isSpectator?: boolean; onChatInputChange?: (v: string) => void}) => (
        <GameChatPanel messages={messages} chatInput={props.chatInput ?? ''} onChatInputChange={props.onChatInputChange ?? vi.fn()}
                       onSendMessage={vi.fn()} onSendPreset={vi.fn()} isSpectator={props.isSpectator ?? false}
                       onLeaveSpectate={vi.fn()} myName="alice" fill={props.fill}/>
    );

    it('the wide chat offers emoji that go into the message, and names its send button', () => {
        const change = vi.fn();
        render(panel({fill: true, chatInput: 'gg', onChatInputChange: change}));
        expect(screen.getByTestId('chat-emoji')).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', {name: 'Add 👍'}));
        expect(change).toHaveBeenCalledWith('gg👍');
        expect(screen.getByTestId('chat-send')).toHaveTextContent('Send');
    });

    it('an emoji that would pass the length limit is not added', () => {
        const change = vi.fn();
        render(panel({fill: true, chatInput: 'x'.repeat(140), onChatInputChange: change}));
        fireEvent.click(screen.getByRole('button', {name: 'Add 🔥'}));
        expect(change).toHaveBeenCalledWith('x'.repeat(140));
    });

    it('the compact chat, a spectator and kid mode have no emoji row', () => {
        const {unmount} = render(panel({fill: false}));
        expect(screen.queryByTestId('chat-emoji')).toBeNull();
        expect(screen.getByTestId('chat-send')).not.toHaveTextContent('Send');
        unmount();
        const spectator = render(panel({fill: true, isSpectator: true}));
        expect(screen.queryByTestId('chat-emoji')).toBeNull();
        spectator.unmount();
        setKidModeOn(true);
        render(panel({fill: true}));
        expect(screen.queryByTestId('chat-emoji')).toBeNull();
    });
});

describe('GameChatPanel: status dots (task 44.1)', () => {
    afterEach(forgetPresence);

    it("every message's author carries the status dot: after the game it tells whether the opponent is still here", async () => {
        answerPresence({bob: 'offline'});
        renderPanel();
        const dots = await screen.findAllByTestId('presence-dot');
        expect(dots).toHaveLength(messages.length);
        for (const dot of dots) {
            expect(dot).toHaveAttribute('data-status', 'offline');
            expect(dot.nextElementSibling).toHaveTextContent('bob:');
        }
    });
});
