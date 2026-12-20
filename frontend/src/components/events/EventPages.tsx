// --- FILE: frontend/src/components/events/EventPages.tsx ---
// Custom tournaments (sprint 47, task 47.5b; concept - docs/owner-decisions/README.md, section 15): /events lists them
// (open to anyone, the ones that let me in, my own) with the button to announce one; /events/:id is the tournament's page -
// its rules, who may enter, entering (with the code of a code tournament), check-in, a requested bye, leaving and, for
// the organiser, the code to share, cancelling, removing a player with a reason (task 47.5) and a Swiss's pairs kept
// apart (task 47.3c: two entered players who do not meet while another pairing exists); the organiser's log is
// shown to the organiser and the tournament's players (section 15.7). The games and the table are the tournament's arena page
// (/arenas/:arenaId), which sends a player back here to enter. Data: services/events.ts; every rule is the server's.

import {useCallback, useEffect, useState} from 'react';
import {Link, useParams} from 'react-router-dom';
import {CalendarPlus, LogIn, Swords, Users} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {getToken} from '../../services/authToken';
import {controlLabel} from '../../services/arenas';
import {eventsApi, REMOVE_REASONS} from '../../services/events';
import type {EventCard, EventLogEntry, EventPlayer, EventRoster, EventScope, RemoveReason} from '../../services/events';
import {confirmAction} from '../../services/confirm';
import {showFailure} from '../../services/failures';
import {playerLabel} from '../PlayerNameLink';
import {everyWhileVisible} from '../../hooks/useTick';
import {Button, ButtonLink, buttonClasses} from '../ui/Button';
import {EmptyState} from '../ui/Indicators';
import {requestSignIn} from '../../services/signInRequest';
import {TOURNAMENT_PAGE_WIDTH} from '../nav/pageWidths';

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
        <div className={`w-full ${TOURNAMENT_PAGE_WIDTH['/events']} mx-auto p-3 flex flex-col gap-4 text-boxwood-light`} data-testid="events-page">
            <header className="flex flex-wrap items-center justify-between gap-2">
                <h1 className="text-2xl font-bold text-amber-200 flex items-center gap-2"><Swords className="text-amber-400"/> {t('events.title')}</h1>
                {signedIn && (
                    <Link to="/events/new" data-testid="events-new"
                          className={buttonClasses('primary', 'lg', 'flex')}>
                        <CalendarPlus size={16}/> {t('events.new')}
                    </Link>
                )}
            </header>
            <p className="text-boxwood/85">{t('events.intro')}</p>
            {/* A visitor has only the open tab: a lone tab is no choice, so the row is not drawn. */}
            {signedIn && <nav className="flex flex-wrap gap-2" role="tablist">
                {SCOPES.map((s) => (
                    <button key={s} type="button" role="tab" aria-selected={scope === s} onClick={() => setScope(s)}
                            data-testid={`events-tab-${s}`}
                            className={`px-3 py-1.5 rounded border ${scope === s ? 'border-amber-400 text-amber-200' : 'border-acacia-dark text-boxwood/80'}`}>
                        {t(`events.scopes.${s}`)}
                    </button>
                ))}
            </nav>}
            {events === null ? <p className="text-sm text-boxwood/60" data-testid="events-loading">{t('events.loading')}</p>
                : events.length === 0 ? (
                    // An empty list is an invitation: whoever is signed in can announce a tournament (visual pass, step 8).
                    <div data-testid="events-empty">
                        <EmptyState icon={<CalendarPlus size={28}/>} title={t('events.empty')}
                                    description={t(signedIn ? 'events.emptyHint' : 'events.emptyGuest')}
                                    action={signedIn
                                        ? <ButtonLink to="/events/new" variant="primary" data-testid="events-empty-new">{t('events.new')}</ButtonLink>
                                        : <Button icon={<LogIn size={15}/>} onClick={requestSignIn} data-testid="events-empty-sign-in">{t('nav.login')}</Button>}/>
                    </div>
                ) : (
                <ul className="flex flex-col gap-2">
                    {events.map((e) => (
                        <li key={e.id}>
                            <Link to={`/events/${e.id}`} data-testid={`event-${e.id}`}
                                  className="flex flex-col gap-0.5 px-3 py-2 rounded-md border bg-acacia border-acacia-light/70 hover:border-amber-500 transition-colors focus-visible:outline-2 focus-visible:outline-amber-300">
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

/** The organiser's list of players: each with the reason to choose and the button to remove them (task 47.5). */
function OrganiserPlayers({players, busy, onRemove}: {
    players: EventPlayer[]; busy: boolean; onRemove: (player: EventPlayer, reason: RemoveReason) => void;
}) {
    const {t} = useI18n();
    const [reasons, setReasons] = useState<Record<number, RemoveReason>>({});
    if (players.length === 0) return <p className="text-sm text-boxwood/70">{t('events.noPlayers')}</p>;
    return (
        <ul className="flex flex-col gap-1.5" data-testid="event-players">
            {players.map((p) => {
                const reason = reasons[p.entry] ?? 'no_show';
                return (
                    <li key={p.entry} className="flex flex-wrap items-center gap-2 text-sm">
                        <span className="font-bold">{playerLabel(p.username, t)}</span>
                        {p.withdrawn && <span className="text-xs text-boxwood/60">{t('events.withdrawnMark')}</span>}
                        {!p.withdrawn && (
                            <>
                                <select value={reason} aria-label={t('events.reasonLabel')} data-testid={`event-reason-${p.entry}`}
                                        onChange={(e) => setReasons({...reasons, [p.entry]: e.target.value as RemoveReason})}
                                        className="field px-1 py-0.5 border-acacia-dark">
                                    {REMOVE_REASONS.map((r) => <option key={r} value={r}>{t(`events.reasons.${r}`)}</option>)}
                                </select>
                                <button type="button" disabled={busy} onClick={() => onRemove(p, reason)} data-testid={`event-remove-${p.entry}`}
                                        className="text-rose-300 hover:underline disabled:opacity-50">{t('events.remove')}</button>
                            </>
                        )}
                    </li>
                );
            })}
        </ul>
    );
}

/**
 * A Swiss's pairs kept apart (task 47.3c): the organiser picks two players still in play and keeps them apart, or lets
 * a pair meet again. The server counts the limit and refuses the organiser's own entry; this only offers the choice.
 */
function ForbiddenPairs({roster, busy, onForbid, onAllow}: {
    roster: EventRoster; busy: boolean; onForbid: (first: number, second: number) => void;
    onAllow: (first: number, second: number) => void;
}) {
    const {t} = useI18n();
    const [first, setFirst] = useState(0);
    const [second, setSecond] = useState(0);
    const playing = roster.players.filter((p) => !p.withdrawn);
    const name = (entry: number) => playerLabel(roster.players.find((p) => p.entry === entry)?.username ?? null, t);
    const full = roster.forbidden_pairs.length >= roster.forbidden_max;
    const chooser = (value: number, set: (entry: number) => void, label: string, testId: string) => (
        <select value={value} aria-label={label} data-testid={testId} onChange={(e) => set(Number(e.target.value))}
                className="field px-1 py-0.5 border-acacia-dark">
            <option value={0}>{label}</option>
            {playing.map((p) => <option key={p.entry} value={p.entry}>{playerLabel(p.username, t)}</option>)}
        </select>
    );
    return (
        <div className="flex flex-col gap-1.5 text-sm" data-testid="event-forbidden">
            <h3 className="font-bold text-amber-200/90">
                {t('events.forbiddenPairs')}{' '}
                <span className="font-normal text-boxwood/70">
                    {t('events.forbiddenCount', {count: roster.forbidden_pairs.length, max: roster.forbidden_max})}
                </span>
            </h3>
            <p className="text-xs text-boxwood/70">{t('events.forbiddenAbout')}</p>
            {roster.forbidden_pairs.length === 0
                ? <p className="text-boxwood/70">{t('events.noForbidden')}</p>
                : (
                    <ul className="flex flex-col gap-1">
                        {roster.forbidden_pairs.map(([a, b]) => (
                            <li key={`${a}-${b}`} className="flex flex-wrap items-center gap-2" data-testid={`event-pair-${a}-${b}`}>
                                <span>{name(a)} — {name(b)}</span>
                                <button type="button" disabled={busy} onClick={() => onAllow(a, b)} data-testid={`event-allow-${a}-${b}`}
                                        className="text-amber-300 hover:underline disabled:opacity-50">{t('events.allow')}</button>
                            </li>
                        ))}
                    </ul>
                )}
            {!full && playing.length >= 2 && (
                <div className="flex flex-wrap items-center gap-2">
                    {chooser(first, setFirst, t('events.forbidFirst'), 'event-forbid-first')}
                    {chooser(second, setSecond, t('events.forbidSecond'), 'event-forbid-second')}
                    <button type="button" disabled={busy || !first || !second || first === second}
                            onClick={() => {
                                onForbid(first, second);
                                setFirst(0);
                                setSecond(0);
                            }}
                            data-testid="event-forbid" className="text-amber-300 hover:underline disabled:opacity-50">
                        {t('events.forbid')}
                    </button>
                </div>
            )}
        </div>
    );
}

/** The organiser's log, newest first (task 47.5): what the organiser did, seen by the tournament's players. */
function OrganiserLog({entries}: { entries: EventLogEntry[] }) {
    const {t, date} = useI18n();
    return (
        <section className="flex flex-col gap-1 p-3 rounded border border-acacia-dark" data-testid="event-log">
            <h2 className="font-bold text-amber-200">{t('events.log')}</h2>
            <p className="text-xs text-boxwood/70">{t('events.logAbout')}</p>
            <ul className="flex flex-col gap-0.5 text-sm">
                {entries.map((e, i) => (
                    <li key={`${e.at}-${i}`}>
                        <span className="text-boxwood/60">{date(e.at, 'numericDateTime')}</span>{' '}
                        {e.kind === 'removed' || e.kind === 'withdrawn'
                            ? t(`events.actions.${e.kind}`, {name: playerLabel(e.username, t), reason: t(`events.reasons.${e.reason ?? 'other'}`)})
                            : t(`events.actions.${e.kind}`)}
                    </li>
                ))}
            </ul>
        </section>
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
    // The organiser's list of players and the log (task 47.5): read again after an action of this page and when the
    // card's entries, round or status change - not on every poll that changes nothing.
    const [roster, setRoster] = useState<EventRoster>({players: [], forbidden_pairs: [], forbidden_max: 0});
    const [log, setLog] = useState<EventLogEntry[]>([]);
    const [acted, setActed] = useState(0);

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
    const organiser = Boolean(event?.me?.organizer);
    // The log concerns the organiser, whoever entered and a removed player; the server refuses anyone else.
    const concerned = organiser || Boolean(event?.me?.joined || event?.me?.removed);
    const changed = event ? `${event.players}/${event.arena.current_round ?? 0}/${event.arena.status}/${event.cancelled}` : '';
    useEffect(() => {
        if (!changed || !concerned) return;
        let current = true;           // a newer card's answer replaces this one
        eventsApi.log(id).then((r) => current && setLog(r.entries)).catch(showFailure('common.networkError'));
        if (organiser && !over) {
            eventsApi.players(id).then((r) => current && setRoster(r)).catch(showFailure('common.networkError'));
        }
        return () => {
            current = false;
        };
    }, [changed, acted, concerned, organiser, over, id]);

    if (!event) {
        return error ? (
            <div className="p-4 flex flex-col gap-2">
                <p role="alert" className="text-rose-300">{renderUiMessage(error, t)}</p>
                <Link to="/events" className="text-sm text-amber-400 hover:underline">{t('events.title')}</Link>
            </div>
        ) : null;
    }

    /**
     * Every action answers with fresh data - the card, or the organiser's list for a pair kept apart (task 47.3c) -
     * then the log is read again; a refusal shows its code's text. One action at a time.
     */
    const run = <T, >(request: () => Promise<T>, apply: (answer: T) => void) => {
        if (busy) return;
        setError(null);
        setBusy(true);
        request().then((answer) => {
            apply(answer);
            setActed((n) => n + 1);
        }).catch((err) => setError(errorMessage(err, 'common.networkError')))
            .finally(() => setBusy(false));
    };
    const act = (request: () => Promise<EventCard>) => run(request, setEvent);
    const actOnPairs = (request: () => Promise<EventRoster>) => run(request, setRoster);
    const remove = (player: EventPlayer, reason: RemoveReason) => {
        const name = playerLabel(player.username, t);
        void confirmAction(t('events.removeConfirm', {name, reason: t(`events.reasons.${reason}`)}),
            {confirmLabel: t('events.remove')})
            .then((yes) => yes && act(() => eventsApi.remove(id, player.entry, reason)));
    };
    const me = event.me;
    const swiss = event.arena.format === 'swiss';
    const scheduled = event.arena.status === 'scheduled';

    return (
        <div className="w-full max-w-3xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="event-page">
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
                    {(event.tiebreaks ?? []).length > 0 && (
                        <li data-testid="event-tiebreaks">{t('events.rules.tiebreaks', {
                            list: (event.tiebreaks ?? []).map((code) => t(`events.tiebreaks.${code}`)).join(', '),
                        })}</li>
                    )}
                </ul>
            )}
            {event.cancelled && <p className="text-rose-300 font-bold" data-testid="event-cancelled">{t('events.cancelledNote')}</p>}
            {me?.removed && <p className="text-rose-300 font-bold" data-testid="event-removed">{t('events.removedNote')}</p>}
            {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
            {me && !over && (
                <div className="flex flex-wrap items-center gap-3" data-testid="event-actions">
                    {me.may_enter && me.needs_code && (
                        <input value={code} onChange={(e) => setCode(e.target.value)} placeholder={t('events.codePlaceholder')}
                               aria-label={t('events.codePlaceholder')} data-testid="event-code"
                               className="field px-2 py-1.5 border-acacia-dark font-mono"/>
                    )}
                    {me.may_enter && (
                        <button type="button" onClick={() => act(() => eventsApi.join(id, code || undefined))} data-testid="event-join"
                                className={buttonClasses('primary', 'lg')}>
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
                    <h3 className="font-bold text-amber-200/90">{t('events.players')}</h3>
                    <OrganiserPlayers players={roster.players} busy={busy} onRemove={remove}/>
                    {/* Shown once the organiser's list has come with its limit: no "0 of 0" before the answer, and
                        nothing from a server without forbidden pairs. */}
                    {swiss && roster.forbidden_max > 0 && (
                        <ForbiddenPairs roster={roster} busy={busy}
                                        onForbid={(a, b) => actOnPairs(() => eventsApi.forbidPair(id, a, b))}
                                        onAllow={(a, b) => actOnPairs(() => eventsApi.allowPair(id, a, b))}/>
                    )}
                </section>
            )}
            {concerned && log.length > 0 && <OrganiserLog entries={log}/>}
            <Link to={`/arenas/${event.arena.id}`} data-testid="event-arena"
                  className="self-start px-4 py-2 rounded border-2 border-amber-600 text-amber-200 hover:border-amber-400">
                {t('events.toTable')}
            </Link>
        </div>
    );
}
