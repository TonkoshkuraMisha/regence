// --- FILE: frontend/src/components/chessboard/GameChatPanel.tsx ---
// Game chat: message feed, quick replies and an input field; visible in a game against a human and when spectating. Messages
// go over the WebSocket (the chat_message action and event, the useGameSocket hook), the server limits the rate. Only the
// players of the game may write: a spectator reads the chat, and the server would reject their message (code chat_forbidden). A quick
// reply is sent as a code and shown to everyone in their own language. A typed message from another player can be
// reported: POST /moderation/reports (services/moderation.ts); the last 50 messages are kept in memory.
// Height (task 44.3, owner request 08.12.2026): with `fill` - the Chat tab open on a wide screen - the panel takes all the
// free height of the side column and the feed grows with it, the input stays at the bottom; elsewhere (a phone, a spectator
// reading the chat under the moves) the feed keeps its compact height. A new message scrolls the feed to the bottom only
// while the reader is already there (within STICK_TO_BOTTOM_PX), so reading older messages is not interrupted. The wide
// chat also reads at a larger size (owner request 09.12: messages at 12 px were hard to read): FILL_TEXT for the feed and
// the input, FILL_FLAG for the report flag.
// A player can block the opponent right here (task 46.8): the block icon (social/BlockButton.tsx, the rule the profile and
// the feed share) next to the opponent's messages; the server then closes the chat both ways (chat_closed), so the panel
// says so and stops offering the input. Spectators see no block icon - the chat they read is not between them and a player.
// Each message's author carries the status dot (PresenceDot, task 44.1): after the game it tells whether the opponent is still here.

import {useLayoutEffect, useRef, useState} from 'react';
import {Flag, MessageSquare, Send} from 'lucide-react';
import {moderationApi} from '../../services/moderation';
import {useI18n} from '../../i18n';
import {QUICK_CHAT_PRESETS} from './types';
import {useKidMode} from '../../services/kidMode';
import {CHAT_EMOJI, CHAT_TEXT_MAX, withEmoji} from './gameChat';
import {BlockButton} from '../social/BlockButton';
import {NameWithStatus} from '../PresenceDot';
import type {ChatMessageItem, ChatPresetId} from './types';
import {showFailure} from '../../services/failures';

export interface GameChatPanelProps {
    messages: ChatMessageItem[];
    chatInput: string;
    onChatInputChange: (value: string) => void;
    onSendMessage: () => void;
    onSendPreset: (preset: ChatPresetId) => void;
    /** The "leave spectating" button is visible only to a spectator, not to the game's participants. */
    isSpectator: boolean;
    onLeaveSpectate: () => void;
    /** Own name and the game: for reporting an opponent's message (task 17.4). */
    myName?: string;
    gameId?: number | null;
    /** Take the free height of the side column (the Chat tab open on a wide screen, task 44.3). */
    fill?: boolean;
}

/** How close to the bottom (px) the reader must be for a new message to scroll the feed down. */
export const STICK_TO_BOTTOM_PX = 40;
/** Text size of the wide chat's feed and input: 12 px on a narrow screen, 16 px from xl (owner request 09.12). */
const FILL_TEXT = 'text-xs xl:text-base';
/** The report flag next to a message of the wide chat, px (it follows the larger text). */
const FILL_FLAG = 12;

/** No message reported yet in this game (a shared empty set, so the mark does not change identity each render). */
const NONE_REPORTED: ReadonlySet<number> = new Set();

/** Game chat: message feed, quick replies and an input field. Visible only in PvP/spectating. */
export function GameChatPanel({
    messages, chatInput, onChatInputChange, onSendMessage, onSendPreset, isSpectator, onLeaveSpectate, myName, gameId,
    fill = false,
}: GameChatPanelProps) {
    const {t} = useI18n();
    // Kid mode (task 23.1): only quick phrases - free text is neither shown nor typed (the server refuses it in such a game).
    const kidMode = useKidMode();
    const shown = kidMode ? messages.filter((msg) => msg.preset) : messages;
    // Both marks below belong to the game they were made in: the board keeps this panel mounted when a new game
    // replaces the old one, and a block or a report must not carry over to it (cold audit 16.12).
    // Numbers of messages that have already been reported: a mark instead of the flag (also when sending failed).
    const [reportedIn, setReportedIn] = useState<{game: typeof gameId; indices: Set<number>}>({game: gameId, indices: new Set()});
    const reported = reportedIn.game === gameId ? reportedIn.indices : NONE_REPORTED;
    const report = (index: number, sender: string, text: string) => {
        const game = gameId;
        moderationApi.report({target: sender, kind: 'message', reason: 'abuse', message_text: text, game_id: gameId ?? null})
            .catch(showFailure())
            .finally(() => setReportedIn((s) => ({game, indices: new Set(s.game === game ? s.indices : []).add(index)})));
    };
    // The opponent this player blocked from the chat: the chat is closed from then on, so there is nothing to type into.
    const [blockedIn, setBlockedIn] = useState<{game: typeof gameId; name: string} | null>(null);
    const blockedName = blockedIn !== null && blockedIn.game === gameId ? blockedIn.name : null;
    const setBlockedName = (name: string) => setBlockedIn({game: gameId, name});
    const writer = !isSpectator && blockedName === null;
    const feedRef = useRef<HTMLDivElement>(null);
    const atBottom = useRef(true);
    const onFeedScroll = () => {
        const feed = feedRef.current;
        if (feed) atBottom.current = feed.scrollHeight - feed.scrollTop - feed.clientHeight <= STICK_TO_BOTTOM_PX;
    };
    useLayoutEffect(() => {
        const feed = feedRef.current;
        if (feed && atBottom.current) feed.scrollTop = feed.scrollHeight;
    }, [shown.length, fill]);
    // On a wide screen with `fill` the panel grows into the column (at least 16rem, so a short window still leaves room
    // to read; the column scrolls then) and the feed takes what the title, phrases and input leave.
    const panelSize = fill ? 'shrink-0 xl:shrink xl:flex-1 xl:min-h-64' : 'shrink-0';
    const feedSize = fill ? 'h-16 xl:h-auto xl:flex-1 xl:min-h-0' : 'h-16';
    const textSize = fill ? FILL_TEXT : 'text-xs';
    return (
        <div className={`bg-acacia-dark p-2 rounded-md border border-amber-900/50 flex flex-col gap-1.5 ${panelSize}`}
             data-testid="game-chat-panel">
            <div className="flex items-center justify-between text-xs text-amber-400 font-bold">
                <span className="flex items-center gap-1.5">
                    <MessageSquare size={13}/> {t('chat.title')}
                </span>
                {isSpectator && (
                    <button
                        type="button"
                        onClick={onLeaveSpectate}
                        className="text-rose-300 hover:text-rose-200 underline text-xs font-sans cursor-pointer"
                    >
                        {t('chat.leaveSpectating')}
                    </button>
                )}
            </div>

            <div ref={feedRef} onScroll={onFeedScroll} data-testid="game-chat-feed"
                className={`${feedSize} overflow-y-auto bg-black/40 rounded p-2 ${textSize} space-y-1 font-sans border border-amber-950/50 [&::-webkit-scrollbar]:w-1 [&::-webkit-scrollbar-thumb]:bg-amber-900/50`}>
                {shown.length === 0 ? (
                    <div className="h-full flex items-center justify-center text-xs text-boxwood/45 italic">
                        {t(isSpectator ? 'chat.emptySpectator' : 'chat.emptyPlayer')}
                    </div>
                ) : (
                    shown.map((msg, i) => (
                        <div key={i} className="leading-snug wrap-break-word">
                            <NameWithStatus username={msg.sender} className="mr-1.5">
                                <span className="font-bold text-amber-300">{msg.sender}:</span>
                            </NameWithStatus>
                            <span className="text-boxwood-light">{msg.preset ? t(`chat.presets.${msg.preset}`) : msg.text}</span>
                            {!msg.preset && msg.text && myName && msg.sender !== myName && (
                                reported.has(i)
                                    ? <span className="ml-1 text-boxwood/50">{t('moderation.reportSent')}</span>
                                    : <button type="button" onClick={() => report(i, msg.sender, msg.text)} aria-label={t('moderation.reportMessage')}
                                              data-testid={`report-message-${i}`} className="ml-1 text-rose-300/70 hover:text-rose-300 align-middle">
                                        <Flag size={fill ? FILL_FLAG : 10} className="inline"/>
                                    </button>
                            )}
                            {writer && myName && msg.sender !== myName && (
                                <span className="ml-1"><BlockButton username={msg.sender} size={fill ? FILL_FLAG : 10} onBlocked={setBlockedName}/></span>
                            )}
                        </div>
                    ))
                )}
            </div>

            {/* Only the players may write in the game chat (the server rejects spectators' messages). */}
            {isSpectator && (
                <div className="text-xs text-boxwood/60 italic">{t('chat.spectatorReadOnly')}</div>
            )}

            {blockedName !== null && (
                <div className="text-xs text-boxwood/60 italic" data-testid="chat-blocked">{t('chat.blockedNotice', {name: blockedName})}</div>
            )}

            {writer && <div className="flex flex-wrap gap-1">
                {QUICK_CHAT_PRESETS.map((preset) => (
                    <button
                        key={preset}
                        type="button"
                        onClick={() => onSendPreset(preset)}
                        className="px-2 py-0.5 rounded bg-black/40 hover:bg-amber-900/50 border border-amber-800/40 text-xs text-amber-200 transition cursor-pointer"
                    >
                        {t(`chat.presets.${preset}`)}
                    </button>
                ))}
            </div>}

            {!isSpectator && kidMode && (
                <div className="text-xs text-boxwood/60 italic" data-testid="chat-kid-mode">{t('chat.kidModeNote')}</div>
            )}

            {/* The free space of the wide chat (task 44.3): emoji for the message; a phone uses its own emoji keyboard. */}
            {fill && writer && !kidMode && (
                <div className="hidden xl:flex flex-wrap gap-1" data-testid="chat-emoji">
                    {CHAT_EMOJI.map((emoji) => (
                        <button
                            key={emoji}
                            type="button"
                            onClick={() => onChatInputChange(withEmoji(chatInput, emoji))}
                            aria-label={t('chat.addEmoji', {emoji})}
                            className="w-8 h-8 rounded bg-black/40 hover:bg-amber-900/50 border border-amber-800/40 text-base leading-none transition cursor-pointer"
                        >
                            {emoji}
                        </button>
                    ))}
                </div>
            )}

            {writer && !kidMode && <form
                onSubmit={(e) => {
                    e.preventDefault();
                    onSendMessage();
                }}
                className="flex gap-1.5"
            >
                {/* The field gives way and the button keeps its size: in the narrow side column (310 px from 1280 px, task
                    48.41) the field's default width pushed the button past the column's edge. */}
                <input
                    type="text"
                    maxLength={CHAT_TEXT_MAX}
                    value={chatInput}
                    onChange={(e) => onChatInputChange(e.target.value)}
                    placeholder={t('chat.placeholder')}
                    className={`flex-1 min-w-0 bg-black/50 border border-amber-800/50 rounded px-2.5 py-1 ${textSize} text-amber-100 outline-none focus:border-amber-500 font-sans`}
                />
                <button
                    type="submit"
                    className={`shrink-0 px-3 py-1 bg-amber-700 hover:bg-amber-600 text-amber-100 rounded text-xs font-bold flex items-center justify-center gap-1.5 transition cursor-pointer ${fill ? 'xl:px-4 xl:py-1.5 xl:text-sm' : ''}`}
                    title={t('chat.send')}
                    aria-label={t('chat.send')}
                    data-testid="chat-send"
                >
                    <Send size={fill ? 15 : 13}/>
                    {/* The wide chat names the button next to its paper plane (task 44.3). */}
                    {fill && <span className="hidden xl:inline">{t('chat.send')}</span>}
                </button>
            </form>}
        </div>
    );
}
