// --- FILE: frontend/src/components/arena/ArenaChat.tsx ---
// The tournament chat (owner request 13.12.2026): one conversation of an arena's participants, under the standings (beside them on a wide window, owner request 19.12) on the
// arena page. Data: GET /arenas/{id}/chat (lines newer than the last id this page has, every CHAT_POLL_MS while the tab
// is visible and the arena runs - a finished arena is read once, like its table, task 39.13) and POST /arenas/{id}/chat (src/api/arenas.py, src/services/arena_chat.py). The server decides everything:
// who may write (can_write - a participant, not a child, not chat-banned), what a child sees (nothing: kid_mode), whose
// lines are hidden (a block either way) and whose name is masked; the page only shows it. A line of another player
// carries the report flag (checked by the server against the chat's copy).
import {useCallback, useEffect, useRef, useState} from 'react';
import type {FormEvent} from 'react';
import {MessageSquare, Send} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {arenasApi} from '../../services/arenas';
import type {ArenaChat as ArenaChatState, ArenaChatLine} from '../../services/arenas';
import {quietFailure} from '../../services/failures';
import {everyWhileVisible} from '../../hooks/useTick';
import {playerLabel} from '../PlayerNameLink';
import {MessageReportButton} from '../social/Civility';
import {buttonClasses} from '../ui/Button';

/** How often an open arena page asks for new chat lines, ms. */
export const CHAT_POLL_MS = 4000;
/** How many lines the page keeps (the server keeps as many: arena_chat.KEEP). */
export const CHAT_SHOWN = 100;
/** The longest line, characters (arena_chat.MAX_TEXT). */
export const CHAT_MAX_TEXT = 300;
/** How close to the end of the list counts as "reading the newest lines", px. */
const SCROLL_SLACK_PX = 24;

/** Lines so far plus the newly read ones: each id once, in order, the last CHAT_SHOWN. */
export function mergeLines(shown: ArenaChatLine[], incoming: ArenaChatLine[]): ArenaChatLine[] {
    const known = new Set(shown.map((line) => line.id));
    return [...shown, ...incoming.filter((line) => !known.has(line.id))].slice(-CHAT_SHOWN);
}

export function ArenaChat({arenaId, live}: { arenaId: number; live: boolean }) {
    const {t} = useI18n();
    const [state, setState] = useState<Omit<ArenaChatState, 'lines'> | null>(null);
    const [lines, setLines] = useState<ArenaChatLine[]>([]);
    const [text, setText] = useState('');
    const [error, setError] = useState<UiMessage | null>(null);
    const [sending, setSending] = useState(false);
    const lastIdRef = useRef<string | undefined>(undefined);
    const listRef = useRef<HTMLOListElement | null>(null);

    // Only a poll moves the cursor: one's own line, answered by the POST, may be newer than lines of others not read yet,
    // and a cursor moved past them would skip those for good (review of the chat PR).
    const take = useCallback((incoming: ArenaChatLine[]) => {
        if (incoming.length === 0) return;
        lastIdRef.current = incoming[incoming.length - 1].id;
        setLines((shown) => mergeLines(shown, incoming));
    }, []);

    const poll = useCallback(() => {
        arenasApi.chat(arenaId, lastIdRef.current).then((data) => {
            setState({can_write: data.can_write === true, kid_mode: data.kid_mode === true});
            take(Array.isArray(data.lines) ? data.lines : []);
        }).catch(quietFailure('arena chat'));
    }, [arenaId, take]);

    useEffect(() => {
        lastIdRef.current = undefined;
        setLines([]);
        poll();
        return live ? everyWhileVisible(poll, CHAT_POLL_MS) : undefined;
    }, [poll, live]);

    // The newest line stays in view inside the list (the page itself does not move) - unless the reader scrolled up to
    // read earlier lines: then a new line does not pull them down.
    const atBottomRef = useRef(true);
    useEffect(() => {
        const list = listRef.current;
        if (list && atBottomRef.current) list.scrollTop = list.scrollHeight;
    }, [lines]);

    const send = (event: FormEvent) => {
        event.preventDefault();
        if (!text.trim() || sending) return;
        setSending(true);
        setError(null);
        arenasApi.say(arenaId, text).then((line) => {
            setText('');
            setLines((shown) => mergeLines(shown, [line]));     // shown at once; the cursor stays for the poll
            poll();
        }).catch((err) => setError(errorMessage(err, 'common.networkError')))
            .finally(() => setSending(false));
    };

    if (state === null) return null;
    return (
        <section className="bg-acacia p-3 rounded-lg border border-acacia-light/70 flex flex-col gap-2" data-testid="arena-chat">
            <h2 className="font-bold text-amber-200 flex items-center gap-1.5"><MessageSquare size={16}/> {t('arenas.chat.title')}</h2>
            {state.kid_mode ? (
                <p className="text-sm text-boxwood/70" data-testid="arena-chat-kid-mode">{t('arenas.chat.kidMode')}</p>
            ) : (
                <>
                    {lines.length === 0 ? <p className="text-sm text-boxwood/70" data-testid="arena-chat-empty">{t('arenas.chat.empty')}</p> : (
                        <ol ref={listRef} className="max-h-64 xl:max-h-[50dvh] overflow-y-auto flex flex-col gap-1 text-sm" data-testid="arena-chat-lines"
                            onScroll={(e) => {
                                const list = e.currentTarget;
                                atBottomRef.current = list.scrollHeight - list.scrollTop - list.clientHeight < SCROLL_SLACK_PX;
                            }}>
                            {lines.map((line) => (
                                <li key={line.id} className="group flex items-start gap-2" data-testid="arena-chat-line">
                                    <span className={`shrink-0 font-semibold ${line.mine ? 'text-amber-300' : 'text-boxwood-light'}`}>
                                        {playerLabel(line.from, t)}
                                    </span>
                                    <span className="min-w-0 break-words text-boxwood">{line.text}</span>
                                    {!line.mine && line.from && (
                                        <span className="ml-auto shrink-0 opacity-60 group-hover:opacity-100">
                                            <MessageReportButton target={line.from} text={line.text} arenaId={arenaId}/>
                                        </span>
                                    )}
                                </li>
                            ))}
                        </ol>
                    )}
                    {state.can_write ? (
                        <form onSubmit={send} className="flex gap-2">
                            <input value={text} onChange={(e) => setText(e.target.value)} maxLength={CHAT_MAX_TEXT}
                                   placeholder={t('arenas.chat.placeholder')} aria-label={t('arenas.chat.placeholder')}
                                   data-testid="arena-chat-input" className="field flex-1 min-w-0"/>
                            <button type="submit" disabled={sending || !text.trim()} data-testid="arena-chat-send"
                                    className={buttonClasses('primary', 'md')}>
                                <Send size={14}/> {t('arenas.chat.send')}
                            </button>
                        </form>
                    ) : (
                        <p className="text-xs text-boxwood/60" data-testid="arena-chat-readonly">{t('arenas.chat.participantsOnly')}</p>
                    )}
                    {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
                </>
            )}
        </section>
    );
}
