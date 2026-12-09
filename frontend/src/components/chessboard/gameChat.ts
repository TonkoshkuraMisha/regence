// --- FILE: frontend/src/components/chessboard/gameChat.ts ---
// Game chat: parsing the chat_message event and sending a message over the shared WebSocket (services/gameSocket). The server
// (src/api/websockets.py, the chat_message action) truncates the text to CHAT_TEXT_MAX characters and lets only the game's players
// write. A quick phrase is sent as a code (preset), and everyone sees it in their own language. Shared by the main board
// (hooks/useGameSocket.ts) and the Fischer Random game against a human (chess960/Chess960LiveGame.tsx, the useGameChat hook).
// The feed survives a reload (task 44.8): a player who opens a game asks the server for the chat so far (chat_history;
// src/api/websockets.py, game_chat_log) and merges it with what arrived live (mergeChat).

import {useEffect, useState} from 'react';
import {gameSocket} from '../../services/gameSocket';
import {isChatPreset} from './types';
import type {ChatMessageItem, ChatPresetId} from './types';

/** Length of one's own message, as the server truncates it (raw_text[:140] in src/api/websockets.py). */
export const CHAT_TEXT_MAX = 140;
/**
 * Emoji the wide chat offers under its input (task 44.3, the owner's request of 08.12: the free space under the chat for
 * emoji and a clear send button). One click adds one to the message being typed; a phone keeps its own emoji keyboard.
 */
export const CHAT_EMOJI = ['👍', '👏', '😊', '😮', '😅', '🤝', '🔥', '♟️'] as const;

/** The message with an emoji added at its end, if it still fits CHAT_TEXT_MAX; otherwise the message unchanged. */
export function withEmoji(text: string, emoji: string): string {
    const next = text + emoji;
    return next.length <= CHAT_TEXT_MAX ? next : text;
}
/** How many of the latest messages are kept in page memory. */
export const CHAT_HISTORY = 50;

/** Message from a chat_message event; empty or without a sender gives null. */
export function chatItemFrom(data: { sender?: string; text?: string; preset?: unknown; timestamp?: number }): ChatMessageItem | null {
    const preset = isChatPreset(data.preset) ? data.preset : undefined;
    if (!data.sender || (!data.text && !preset)) return null;
    return {sender: data.sender, text: preset ? '' : data.text ?? '', ...(preset ? {preset} : {}), timestamp: data.timestamp || Date.now()};
}

/** Ask the server for the game's chat so far (a player who opened the game again: a reload, a lost connection). */
export function requestChatHistory(gameId: number): void {
    gameSocket.send('chat_history', {game_id: gameId});
}

/** The messages of a chat_history event; unreadable ones are skipped. */
export function chatHistoryFrom(data: { messages?: unknown }): ChatMessageItem[] {
    const list = Array.isArray(data.messages) ? data.messages : [];
    return list.map((raw) => chatItemFrom(raw as Parameters<typeof chatItemFrom>[0])).filter((item): item is ChatMessageItem => item !== null);
}

/** One message's identity: the server stamps it once, and the live event and the history carry the same stamp. */
const chatKey = (item: ChatMessageItem) => `${item.sender}|${item.timestamp}|${item.text}|${item.preset ?? ''}`;

/**
 * The server's history merged with the feed already on the page: each message once (the same sender, time, text and
 * phrase), in time order, the last CHAT_HISTORY. A live message that came while the history was on its way is kept.
 */
export function mergeChat(current: ChatMessageItem[], history: ChatMessageItem[]): ChatMessageItem[] {
    const byKey = new Map<string, ChatMessageItem>();
    for (const item of [...history, ...current]) byKey.set(chatKey(item), item);
    return [...byKey.values()].sort((a, b) => a.timestamp - b.timestamp).slice(-CHAT_HISTORY);
}

/**
 * Append a live message to the feed, keeping the last CHAT_HISTORY. A message already there is not added again (task
 * 39.59): the history asked for on opening the game may already hold a message whose live event arrives after it.
 */
export function appendChat(list: ChatMessageItem[], item: ChatMessageItem): ChatMessageItem[] {
    const key = chatKey(item);
    if (list.some((existing) => chatKey(existing) === key)) return list;
    return [...list.slice(-(CHAT_HISTORY - 1)), item];
}

/** Send one's own text to the game chat; an empty one is not sent. Returns whether the message was sent. */
export function sendChatText(gameId: number, text: string): boolean {
    const message = text.trim();
    if (!message) return false;
    gameSocket.send('chat_message', {game_id: gameId, text: message.slice(0, CHAT_TEXT_MAX)});
    return true;
}

/** Send a quick phrase by code. */
export function sendChatPreset(gameId: number, preset: ChatPresetId): void {
    gameSocket.send('chat_message', {game_id: gameId, preset});
}

/**
 * Chat of a single game for pages outside the main board: subscription to this game's chat_message, the feed and the input field.
 * Changing the game (a rematch) clears the feed.
 */
export function useGameChat(gameId: number | null) {
    const [messages, setMessages] = useState<ChatMessageItem[]>([]);
    const [input, setInput] = useState('');
    useEffect(() => {
        setMessages([]);
        if (gameId === null) return;
        const onChat = (data: { game_id?: number | string; sender?: string; text?: string; preset?: unknown; timestamp?: number }) => {
            if (Number(data.game_id) !== gameId) return;
            const item = chatItemFrom(data);
            if (item) setMessages((list) => appendChat(list, item));
        };
        const onHistory = (data: { game_id?: number | string; messages?: unknown }) => {
            if (Number(data.game_id) === gameId) setMessages((list) => mergeChat(list, chatHistoryFrom(data)));
        };
        // A reconnect without a reload asks again: what was said during the gap comes back (independent review of #715).
        const onConnected = () => requestChatHistory(gameId);
        gameSocket.on('chat_message', onChat);
        gameSocket.on('chat_history', onHistory);
        gameSocket.on('connected', onConnected);
        requestChatHistory(gameId);
        return () => {
            gameSocket.off('chat_message', onChat);
            gameSocket.off('chat_history', onHistory);
            gameSocket.off('connected', onConnected);
        };
    }, [gameId]);
    return {
        messages, input, setInput,
        send: () => {
            if (gameId !== null && sendChatText(gameId, input)) setInput('');
        },
        sendPreset: (preset: ChatPresetId) => {
            if (gameId !== null) sendChatPreset(gameId, preset);
        },
    };
}
