// --- FILE: frontend/src/components/social/MessagesPage.tsx ---
// Direct messages (task 30.1): conversations on the left, on the right a conversation with a player and an input field with a card attachment
// (game, position, puzzle, lesson, tournament). Below the list are "Who can message me" and a blocklist. A new message
// arrives as a "direct_message" event from the socket (if it is open) and by polling every POLL_MS.
// Other pages open a conversation with a ready attachment: navigate('/messages/<name>', {state: {attach: {kind, ref}}}).
// Data: services/messages.ts, messagesApi (/api/v1/messages: conversations, a conversation with a player 50 messages at a time,
// sending, reading, hiding, blocking, the "Who can message me" setting); the text is up to 1000 characters (BODY_MAX in
// src/services/direct_messages.py). After changes the page sends a window event regence:dm-changed, by which
// the bell (SocialHeader.tsx) refreshes the unread count. Route is App.tsx.

import {useCallback, useEffect, useRef, useState} from 'react';
import type {FormEvent, KeyboardEvent} from 'react';
import {Link, useLocation, useNavigate, useParams} from 'react-router-dom';
import {PlayerMarks} from '../PlayerMarks';
import {ArrowLeft, Ban, EyeOff, MessageSquare, Paperclip, Send} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage, serverErrorMessage} from '../../services/apiErrors';
import {getToken} from '../../services/authToken';
import {gameSocket} from '../../services/gameSocket';
import {useReleaseHold} from '../../services/releaseCheck';
import {messagesApi} from '../../services/messages';
import type {Conversation, DmPolicy, DmSettings, Thread} from '../../services/messages';
import {AttachmentCard} from './AttachmentCard';
import {AttachmentPicker} from './AttachmentPicker';
import type {AttachmentDraft} from './AttachmentPicker';
import {FlaggedNotice, HeldNote, isTextFlagged, RulesLink, TextReportButton} from './Civility';
import {DIRECT_MESSAGE_MAX, DIRECT_MESSAGES_PAGE} from '../../config/textLimits';
import {quietFailure, showFailure} from '../../services/failures';
import {confirmAction} from '../../services/confirm';
import {everyWhileVisible} from '../../hooks/useTick';
import {buttonClasses} from '../ui/Button';
import {PageHeader} from '../ui/Page';
import {GuestNotice} from '../GuestNotice';

// Polling period of the conversation list and the open conversation (ms) if no socket event arrived.
export const POLL_MS = 15_000;
// Options of the "who can message me" setting (match POLICIES in src/services/direct_messages.py).
const POLICIES: DmPolicy[] = ['all', 'following', 'nobody'];

/** Conversation list with an unread counter and the last line. */
function ConversationList({items, active}: { items: Conversation[]; active?: string }) {
    const {t} = useI18n();
    if (items.length === 0) return <p className="text-sm text-boxwood/70 p-2" data-testid="dm-empty">{t('dm.empty')}</p>;
    return (
        <ul className="flex flex-col gap-1" data-testid="dm-conversations">
            {items.map((c) => (
                <li key={c.username}>
                    <Link to={`/messages/${encodeURIComponent(c.username)}`}
                          className={`flex flex-col px-2 py-1.5 rounded text-sm hover:bg-black/40 ${active?.toLowerCase() === c.username.toLowerCase() ? 'bg-black/40' : ''}`}>
                        <span className="flex items-center justify-between gap-2">
                            <span className={`font-bold min-w-0 wrap-anywhere ${c.blocked ? 'line-through text-boxwood/60' : ''}`}>{c.username}</span>
                            <PlayerMarks sponsor={c.sponsor} podium={c.podium} link={false}/>
                            {c.unread > 0 && (
                                <span className="text-[11px] px-1.5 rounded-full bg-rose-600 text-white shrink-0">
                                    {t('dm.newCount', {count: c.unread})}
                                </span>
                            )}
                        </span>
                        <span className="text-xs text-boxwood/70 truncate">
                            {c.last.body || (c.last.attachment ? t(`dm.kinds.${c.last.attachment.kind}`) : '')}
                        </span>
                    </Link>
                </li>
            ))}
        </ul>
    );
}

/** The "Who can message me" setting and a blocklist with a return to the list. */
function DmSettingsPanel() {
    const {t} = useI18n();
    const [settings, setSettings] = useState<DmSettings | null>(null);

    useEffect(() => {
        messagesApi.settings().then(setSettings).catch((err) => {
            quietFailure('message settings')(err);
            setSettings(null);
        });
    }, []);

    if (!settings) return null;
    return (
        <div className="mt-4 border-t border-amber-900/40 pt-3 text-sm flex flex-col gap-2" data-testid="dm-settings">
            <label className="flex flex-col gap-1">
                <span className="text-boxwood/80">{t('dm.settings')}</span>
                <select value={settings.dm_policy} data-testid="dm-policy" className="field px-2 py-1"
                        onChange={(e) => messagesApi.setPolicy(e.target.value as DmPolicy).then(setSettings).catch(showFailure())}>
                    {POLICIES.map((p) => <option key={p} value={p}>{t(`dm.policy.${p}`)}</option>)}
                </select>
            </label>
            <div>
                <span className="text-boxwood/80">{t('dm.blockedList')}</span>
                {settings.blocked.length === 0 && <p className="text-xs text-boxwood/60">{t('dm.noneBlocked')}</p>}
                <ul className="flex flex-col gap-1 mt-1">
                    {settings.blocked.map((name) => (
                        <li key={name} className="flex items-center justify-between gap-2">
                            <span className="min-w-0 wrap-anywhere">{name}</span>
                            <button type="button" className="text-xs text-amber-300 hover:underline shrink-0"
                                    onClick={() => messagesApi.unblock(name).then(setSettings).catch(showFailure())}>
                                {t('dm.unblock')}
                            </button>
                        </li>
                    ))}
                </ul>
            </div>
        </div>
    );
}

/** Conversation with one player: loading earlier messages, sending, an attachment, hiding, blocking and the server refusal reason. */
function ThreadView({username, initialAttach, onChanged}: {
    username: string;
    initialAttach: AttachmentDraft | null;
    onChanged: () => void;
}) {
    const {t, date} = useI18n();
    const [thread, setThread] = useState<Thread | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const [body, setBody] = useState('');
    const [draft, setDraft] = useState<AttachmentDraft | null>(initialAttach);
    const [attachOpen, setAttachOpen] = useState(Boolean(initialAttach));
    const [sending, setSending] = useState(false);
    const [hasEarlier, setHasEarlier] = useState(false);
    // A typed message is not lost to a new release's reload (task 45.9).
    useReleaseHold(body.trim() !== '' || draft !== null);
    const [flagged, setFlagged] = useState(false);
    const navigate = useNavigate();
    const bottom = useRef<HTMLDivElement>(null);
    // Parent callback via ref: otherwise each of its re-renders would restart loading the conversation.
    const changed = useRef(onChanged);
    useEffect(() => {
        changed.current = onChanged;
    }, [onChanged]);
    const notifyChanged = useCallback(() => changed.current(), []);

    const load = useCallback(() => {
        messagesApi.thread(username).then((next) => {
            setThread((prev) => {
                if (!prev) setHasEarlier(next.messages.length >= DIRECT_MESSAGES_PAGE);
                // Already loaded earlier messages are not lost on refresh.
                const earlier = prev ? prev.messages.filter((m) => next.messages.length > 0 && m.id < next.messages[0].id) : [];
                return {...next, messages: [...earlier, ...next.messages]};
            });
            setError(null);
            if (next.messages.some((m) => !m.mine && !m.read)) {
                messagesApi.markRead(username).then(notifyChanged).catch(quietFailure('mark messages read'));
            }
        }).catch((err) => setError(errorMessage(err, 'common.networkError')));
    }, [username, notifyChanged]);

    useEffect(() => {
        setThread(null);
        load();
        const stop = everyWhileVisible(load, POLL_MS);   // paused in a hidden tab (task 48.18)
        const onMessage = (data: unknown) => {
            const from = (data as { from?: unknown } | null)?.from;
            if (typeof from === 'string' && from.toLowerCase() === username.toLowerCase()) load();
        };
        gameSocket.on('direct_message', onMessage);
        return () => {
            stop();
            gameSocket.off('direct_message', onMessage);
        };
    }, [username, load]);

    const count = thread?.messages.length ?? 0;
    useEffect(() => {
        bottom.current?.scrollIntoView?.({block: 'nearest'});
    }, [count]);

    const loadEarlier = () => {
        const first = thread?.messages[0];
        if (!first) return;
        messagesApi.thread(username, first.id).then((page) => {
            setHasEarlier(page.messages.length >= DIRECT_MESSAGES_PAGE);
            setThread((prev) => prev && {...prev, messages: [...page.messages, ...prev.messages]});
        }).catch(showFailure('common.networkError'));
    };

    const submit = (e?: FormEvent, sendAnyway = false) => {
        e?.preventDefault();
        const attachment = draft && draft.ref.trim() ? {kind: draft.kind, ref: draft.ref.trim()} : null;
        if (sending || (!body.trim() && !attachment)) return;
        setSending(true);
        setFlagged(false);
        messagesApi.send(username, body, attachment, sendAnyway).then((message) => {
            setThread((prev) => prev && {...prev, messages: [...prev.messages, message]});
            setBody('');
            setDraft(null);
            setAttachOpen(false);
            setError(null);
            notifyChanged();
        }).catch((err) => {
            if (isTextFlagged(err)) setFlagged(true);
            else setError(errorMessage(err, 'common.networkError'));
        }).finally(() => setSending(false));
    };

    const hideConversation = () => messagesApi.hide(username).then(() => {
        notifyChanged();
        navigate('/messages');
    }).catch(showFailure());

    const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
        if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) submit();
    };

    const toggleBlock = async () => {
        if (!thread) return;
        if (thread.blocked) {
            messagesApi.unblock(username).then(() => {
                load();
                notifyChanged();
            }).catch(showFailure());
        } else if (await confirmAction(t('dm.blockConfirm', {name: thread.username}))) {
            messagesApi.block(username).then(() => {
                load();
                notifyChanged();
            }).catch(showFailure());
        }
    };

    const refusal = thread && !thread.can_write && thread.reason
        ? serverErrorMessage(thread.reason, thread.reason_params) : null;

    return (
        <section className="flex flex-col min-h-0 h-full" data-testid="dm-thread">
            {/* On a phone the two actions wrap under the name instead of squeezing it to one letter a line. */}
            <header className="flex flex-wrap items-center gap-x-2 gap-y-1 pb-2 border-b border-amber-900/40">
                <Link to="/messages" className="md:hidden p-1 text-boxwood/80" aria-label={t('dm.back')} title={t('dm.back')}>
                    <ArrowLeft size={18}/>
                </Link>
                <Link to={`/profile/${encodeURIComponent(thread?.username ?? username)}`} data-testid="dm-thread-name"
                      className="flex-1 min-w-32 font-bold wrap-anywhere hover:underline">
                    {thread?.username ?? username}
                </Link>
                <span className="flex items-center gap-3 shrink-0 ml-auto">
                    <button type="button" onClick={() => void hideConversation()} data-testid="dm-hide"
                            className="text-xs flex items-center gap-1 text-boxwood/80 hover:underline">
                        <EyeOff size={12}/> {t('dm.hide')}
                    </button>
                    <button type="button" onClick={toggleBlock} data-testid="dm-block"
                            className="text-xs flex items-center gap-1 text-rose-300 hover:underline">
                        <Ban size={12}/> {t(thread?.blocked ? 'dm.unblock' : 'dm.block')}
                    </button>
                </span>
            </header>
            <div className="flex-1 overflow-y-auto py-2 flex flex-col gap-2 min-h-[200px]" data-testid="dm-messages">
                {hasEarlier && (
                    <button type="button" onClick={loadEarlier} className="self-center text-xs text-amber-300 hover:underline">
                        {t('dm.earlier')}
                    </button>
                )}
                {thread && thread.messages.length === 0 && <p className="text-sm text-boxwood/60 text-center">{t('dm.noMessages')}</p>}
                {thread?.messages.map((m) => (
                    <div key={m.id} className={`flex flex-col max-w-[85%] ${m.mine ? 'self-end items-end' : 'self-start items-start'}`}
                         data-testid={m.mine ? 'dm-mine' : 'dm-theirs'}>
                        {m.body && (
                            <p className={`whitespace-pre-wrap break-words rounded-lg px-3 py-1.5 text-sm ${m.mine ? 'bg-amber-800/70 text-white' : 'bg-black/40'}`}>
                                {m.body}
                            </p>
                        )}
                        {m.attachment && <AttachmentCard attachment={m.attachment}/>}
                        <span className="flex items-center gap-2 text-[11px] text-boxwood/60 mt-0.5">
                            {m.created_at && date(m.created_at, 'short')}
                            {!m.mine && <TextReportButton subject={`dm:${m.id}`}/>}
                        </span>
                        {m.held && <HeldNote/>}
                    </div>
                ))}
                <div ref={bottom}/>
            </div>
            {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
            {refusal ? (
                <p className="text-sm text-boxwood/70 border-t border-amber-900/40 pt-2" data-testid="dm-refusal">{renderUiMessage(refusal, t)}</p>
            ) : (
                <form onSubmit={(e) => submit(e)} className="border-t border-amber-900/40 pt-2 flex flex-col gap-2" data-testid="dm-composer">
                    {flagged && <FlaggedNotice onRephrase={() => setFlagged(false)} onSendAnyway={() => submit(undefined, true)}/>}
                    {attachOpen && <AttachmentPicker draft={draft} onChange={setDraft} testId="dm" onRemove={() => {
                        setDraft(null);
                        setAttachOpen(false);
                    }}/>}
                    <div className="flex items-end gap-2">
                        <button type="button" onClick={() => setAttachOpen((v) => !v)} aria-label={t('dm.attach')} title={t('dm.attach')}
                                data-testid="dm-attach-toggle" className="p-2 rounded hover:bg-black/30 text-boxwood/80">
                            <Paperclip size={18}/>
                        </button>
                        <textarea value={body} onChange={(e) => setBody(e.target.value)} onKeyDown={onKey} rows={2} maxLength={DIRECT_MESSAGE_MAX}
                                  placeholder={t('dm.placeholder')} data-testid="dm-input"
                                  className="field flex-1 min-w-0 px-2 py-1 text-sm resize-none"/>
                        <button type="submit" disabled={sending} aria-label={t('dm.send')} title={t('dm.send')} data-testid="dm-send"
                                className={buttonClasses('primary', 'md')}>
                            <Send size={18}/>
                        </button>
                    </div>
                </form>
            )}
        </section>
    );
}

/** Two-column page: conversations and settings on the left, the selected conversation on the right (one after the other on a narrow screen); requires sign-in. */
export function MessagesPage() {
    const {t} = useI18n();
    const {username} = useParams<{ username?: string }>();
    const location = useLocation();
    const navigate = useNavigate();
    const [items, setItems] = useState<Conversation[]>([]);
    const initialAttach = (location.state as { attach?: AttachmentDraft } | null)?.attach ?? null;

    const refresh = useCallback(() => {
        messagesApi.conversations().then((r) => setItems(r.conversations)).catch(showFailure('common.networkError'));
        window.dispatchEvent(new Event('regence:dm-changed'));
    }, []);

    useEffect(() => {
        if (!getToken()) return;
        refresh();
        const stop = everyWhileVisible(refresh, POLL_MS);   // paused in a hidden tab (task 48.18)
        gameSocket.on('direct_message', refresh);
        return () => {
            stop();
            gameSocket.off('direct_message', refresh);
        };
    }, [refresh]);

    if (!getToken()) {
        return <div className="w-full max-w-md mx-auto p-4"><GuestNotice text="dm.loginRequired" testId="dm-login"/></div>;
    }

    return (
        <div className="max-w-5xl mx-auto w-full px-4 py-4" data-testid="messages-page">
            <div className="mb-3">
                <PageHeader icon={<MessageSquare size={24}/>} title={t('dm.title')} actions={<RulesLink/>}/>
            </div>
            {/* minmax(0, 1fr): the phone's single column may shrink below a long preview (the previews truncate). */}
            <div className="grid grid-cols-[minmax(0,1fr)] md:grid-cols-[260px_minmax(0,1fr)] gap-4 bg-room-dark/80 border border-amber-900/50 rounded-lg p-3 min-h-[60vh]"
                 data-testid="dm-layout">
                <aside className={username ? 'hidden md:block min-w-0' : 'block min-w-0'}>
                    <ConversationList items={items} active={username}/>
                    <DmSettingsPanel/>
                </aside>
                <div className={username ? 'block min-w-0' : 'hidden md:flex items-center justify-center'}>
                    {username ? (
                        <ThreadView key={username} username={username} initialAttach={initialAttach} onChanged={() => {
                            refresh();
                            if (initialAttach) navigate(location.pathname, {replace: true, state: null});
                        }}/>
                    ) : (
                        <p className="text-sm text-boxwood/60">{t('dm.pick')}</p>
                    )}
                </div>
            </div>
        </div>
    );
}
