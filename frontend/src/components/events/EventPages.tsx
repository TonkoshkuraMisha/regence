// --- FILE: frontend/src/components/events/EventPages.tsx ---
// Custom tournaments (sprint 47, task 47.5b; concept - docs/owner-decisions/README.md, section 15): /events lists them
// (open to anyone, the ones that let me in, my own) with the button to announce one; /events/:id is the tournament's page -
// its rules, who may enter, entering (with the code of a code tournament), check-in, a requested bye, leaving and, for
// the organiser, the code to share and cancelling. The games and the table are the tournament's arena page
// (/arenas/:arenaId), which sends a player back here to enter. Data: services/events.ts; every rule is the server's.

import {useCallback, useEffect, useState} from 'react';
import {Link, useParams} from 'react-router-dom';
import {CalendarPlus, Swords, Users} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {getToken} from '../../services/authToken';
import {controlLabel} from '../../services/arenas';
import {eventsApi} from '../../services/events';
import type {EventCard, EventScope} from '../../services/events';
import {showFailure} from '../../services/failures';
import {playerLabel} from '../PlayerNameLink';
import {everyWhileVisible} from '../../hooks/useTick';

const SCOPES: readonly EventScope[] = ['open', 'for_me', 'mine'];
// How often an open tournament page refreshes (ms): entries, the round and the status change while it is open.
const REFRESH_MS = 10_000;

/** The one-line facts of a card: format, control, start, players. */
function facts(event: EventCard, {t, tp, date}: ReturnType<typeof useI18n>): string {
    const format = event.arena.format === 'swiss'
        ? t('events.swissFacts', {rounds: tp('events.rounds', event.arena.rounds ?? 0)}) : t('events.arenaFacts');
    const start = date(event.arena.starts_at, 'numericDateTime');
    return `${format} · ${controlLabel(event.arena)} · ${start} · ${t('events.playersOf', {n: event.players, max: event.max_players})}`;
}

/** The list of tournaments: three tabs and the button to announce one. */
export function EventsPage() {
    const i18n = useI18n();
    const {t} = i18n;
    const signedIn = Boolean(getToken());
    const [scope, setScope] = useState<EventScope>('open');
    // null - the tab is loading (no "nothing here" flash before the answer).
    const [events, setEvents] = useState<EventCard[] | null>(null);
    useEffect(() => {
        let current = true;          // a quick switch of tabs: only the last tab's answer is shown
        setEvents(null);
        eventsApi.list(scope).then((r) => {
            if (current) setEvents(r.events);
        }).catch(showFailure('common.networkError'));
        return () => {
            current = false;
        };
    }, [scope]);
    return (
        <div className="w-full max-w-4xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="events-page">
            <header className="flex flex-wrap items-center justify-between gap-2">
                <h1 className="text-2xl font-bold text-amber-200 flex items-center gap-2"><Swords className="text-amber-400"/> {t('events.title')}</h1>
                {signedIn && (
                    <Link to="/events/new" data-testid="events-new"
                          className="flex items-center gap-1.5 px-3 py-2 rounded bg-amber-700 text-white font-bold">
                        <CalendarPlus size={16}/> {t('events.new')}
                    </Link>
                )}
            </header>
            <p className="text-boxwood/85">{t('events.intro')}</p>
            <nav className="flex flex-wrap gap-2" role="tablist">
                {SCOPES.filter((s) => signedIn || s === 'open').map((s) => (
                    <button key={s} type="button" role="tab" aria-selected={scope === s} onClick={() => setScope(s)}
                            data-testid={`events-tab-${s}`}
                            className={`px-3 py-1.5 rounded border ${scope === s ? 'border-amber-400 text-amber-200' : 'border-acacia-dark text-boxwood/80'}`}>
                        {t(`events.scopes.${s}`)}
                    </button>
                ))}
            </nav>
            {events === null ? <p className="text-sm text-boxwood/60" data-testid="events-loading">{t('events.loading')}</p>
                : events.length === 0 ? <p className="text-sm text-boxwood/70" data-testid="events-empty">{t('events.empty')}</p> : (
                <ul className="flex flex-col gap-2">
                    {events.map((e) => (
                        <li key={e.id}>
                            <Link to={`/events/${e.id}`} data-testid={`event-${e.id}`}
                                  className="flex flex-col gap-0.5 px-3 py-2 rounded border-2 bg-acacia border-acacia-dark hover:border-amber-400">
                                <span className="font-bold">{e.title}{e.cancelled && <span className="ml-2 text-xs text-rose-300">{t('events.cancelled')}</span>}</span>
                                <span className="text-sm text-boxwood/80">{facts(e, i18n)}</span>
                            </Link>
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );
}

/** A tournament's page: the card, the player's actions and the organiser's. */
export function EventPage() {
    const i18n = useI18n();
    const {t} = i18n;
    const {eventId = ''} = useParams<{ eventId: string }>();
    const id = Number(eventId);
    const [event, setEvent] = useState<EventCard | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const [code, setCode] = useState('');
    // An action is on its way: its buttons wait (no double request), and a poll does not overwrite its fresher answer.
    const [busy, setBusy] = useState(false);

    const load = useCallback(() => {
        if (!Number.isInteger(id) || id <= 0) {
            setError({key: 'serverErrors.event_not_found'});
            return;
        }
        eventsApi.get(id).then((card) => {
            setEvent(card);
            setError(null);
        }).catch((err) => setError(errorMessage(err, 'common.networkError')));
    }, [id]);
    useEffect(() => {
        load();
    }, [load]);
    const over = event?.cancelled || event?.arena.status === 'finished';
    useEffect(() => {
        if (over || busy) return;
        return everyWhileVisible(load, REFRESH_MS);   // paused in a hidden tab (task 48.18)
    }, [load, over, busy]);

    if (!event) {
        return error ? (
            <div className="p-4 flex flex-col gap-2">
                <p role="alert" className="text-rose-300">{renderUiMessage(error, t)}</p>
                <Link to="/events" className="text-sm text-amber-400 hover:underline">{t('events.title')}</Link>
            </div>
        ) : null;
    }

    /** Every action answers with the fresh card; a refusal shows its code's text. One action at a time. */
    const act = (request: () => Promise<EventCard>) => {
        if (busy) return;
        setError(null);
        setBusy(true);
        request().then(setEvent).catch((err) => setError(errorMessage(err, 'common.networkError')))
            .finally(() => setBusy(false));
    };
    const me = event.me;
    const swiss = event.arena.format === 'swiss';
    const scheduled = event.arena.status === 'scheduled';

    return (
        <div className="w-full max-w-3xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="event-page">
            <Link to="/events" className="text-sm text-amber-400 hover:underline">{t('events.title')}</Link>
            <h1 className="text-2xl font-bold text-amber-200" data-testid="event-title">{event.title}</h1>
            <p className="text-sm text-boxwood/80">{facts(event, i18n)}</p>
            <p className="text-sm text-boxwood/80 flex items-center gap-1.5">
                <Users size={14}/> {t(`events.audiences.${event.audience}`)} · {t('events.organizer')}: {playerLabel(event.organizer, t)}
            </p>
            {event.description && <p className="whitespace-pre-wrap">{event.description}</p>}
            {swiss && (
                <ul className="text-sm text-boxwood/80 list-disc pl-5" data-testid="event-rules">
                    {event.checkin_minutes > 0 && <li>{t('events.rules.checkin', {minutes: event.checkin_minutes})}</li>}
                    <li>{event.late_rounds > 0 ? t('events.rules.late', {round: event.late_rounds}) : t('events.rules.noLate')}</li>
                    {event.round_gap_s > 0 && <li>{t('events.rules.gap', {minutes: Math.round(event.round_gap_s / 60)})}</li>}
                    <li>{t('events.rules.byes')}</li>
                </ul>
            )}
            {event.cancelled && <p className="text-rose-300 font-bold" data-testid="event-cancelled">{t('events.cancelledNote')}</p>}
            {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
            {me && !over && (
                <div className="flex flex-wrap items-center gap-3" data-testid="event-actions">
                    {me.may_enter && me.needs_code && (
                        <input value={code} onChange={(e) => setCode(e.target.value)} placeholder={t('events.codePlaceholder')}
                               aria-label={t('events.codePlaceholder')} data-testid="event-code"
                               className="px-2 py-1.5 rounded bg-acacia-dark border border-acacia-dark font-mono uppercase"/>
                    )}
                    {me.may_enter && (
                        <button type="button" onClick={() => act(() => eventsApi.join(id, code || undefined))} data-testid="event-join"
                                className="px-4 py-2 rounded bg-amber-700 text-white font-bold">
                            {me.withdrawn ? t('events.comeBack') : t('events.join')}
                        </button>
                    )}
                    {me.checkin_open && !me.checked_in && (
                        <button type="button" onClick={() => act(() => eventsApi.checkIn(id))} data-testid="event-checkin"
                                className="px-4 py-2 rounded bg-emerald-700 text-white font-bold">{t('events.checkIn')}</button>
                    )}
                    {me.checked_in && <span className="text-sm text-emerald-300" data-testid="event-checked-in">{t('events.checkedIn')}</span>}
                    {me.joined && !me.withdrawn && swiss && me.skip_round === null && (
                        <button type="button" onClick={() => act(() => eventsApi.skip(id))} data-testid="event-skip"
                                className="text-sm text-amber-300 hover:underline">{t('events.skip')}</button>
                    )}
                    {me.skip_round !== null && (
                        <span className="text-sm" data-testid="event-skipping">
                            {t('events.skipping', {round: me.skip_round})}{' '}
                            <button type="button" onClick={() => act(() => eventsApi.unskip(id))} className="text-amber-300 hover:underline">{t('events.unskip')}</button>
                        </span>
                    )}
                    {me.joined && !me.withdrawn && (
                        <button type="button" onClick={() => act(() => eventsApi.leave(id))} data-testid="event-leave"
                                className="text-sm text-boxwood/80 hover:underline">{t('events.leave')}</button>
                    )}
                </div>
            )}
            {me?.organizer && !over && (
                <section className="flex flex-col gap-2 p-3 rounded border border-amber-700/60" data-testid="event-organizer">
                    <h2 className="font-bold text-amber-200">{t('events.organizerTools')}</h2>
                    {event.entry_code && <p>{t('events.shareCode')} <span className="font-mono text-lg text-amber-200" data-testid="event-entry-code">{event.entry_code}</span></p>}
                    {scheduled && (
                        <button type="button" onClick={() => act(() => eventsApi.cancel(id))} data-testid="event-cancel"
                                className="self-start text-sm text-rose-300 hover:underline">{t('events.cancel')}</button>
                    )}
                </section>
            )}
            <Link to={`/arenas/${event.arena.id}`} data-testid="event-arena"
                  className="self-start px-4 py-2 rounded border-2 border-amber-600 text-amber-200 hover:border-amber-400">
                {t('events.toTable')}
            </Link>
        </div>
    );
}
