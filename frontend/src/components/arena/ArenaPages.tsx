// --- FILE: frontend/src/components/arena/ArenaPages.tsx ---
// Arenas (task 17.2): /arenas shows current and upcoming arenas; /arenas/:id shows the table, joining and "Play". While the player waits for
// a pair, the page repeats "Play" every WAIT_POLL_MS; as soon as a game is created, a jump to the main board (it
// picks up the game in progress by itself). ArenaBanner is an announcement in the main board lobby. Arenas run on the conference
// schedule (33.4): the name includes the conference; for an arena that has not started, "remind before the start". Conference standings
// (33.6): the player's conference is in the table, under the table are the conference points in this arena. Under the arena list is the
// monthly arena league (33.5, ArenaLeague.tsx). To an arena prize winner (the place from the server awards, me.podium_place) the page shows once
// the prize winner's celebration, the same as after tournaments (TournamentCelebration). A conference match (format
// 'match', ConferenceMatches.tsx): instead of a table, the score and boards; there is no "Play": the round games start by themselves.
// Data: services/arenas.ts, arenasApi (GET /api/v1/arenas, /arenas/current, /arenas/{id}; POST join, ready, remind,
// leave-waiting); the whole arena state is computed by the server (src/services/arena.py), the client only shows and polls.
// Routes are App.tsx; ArenaBanner is rendered by LobbyPanel.tsx, TournamentNowCard by the New game window (NewGameDialog.tsx), ArenaPauseNotice by that window and the tournament tab strip. Entry is open to any registered player, with no strength thresholds.

import {BotMark} from '../PlayerMarks';
import {PresenceDot} from '../PresenceDot';
import {useCallback, useEffect, useRef, useState} from 'react';
import {Link, useLocation, useNavigate, useParams} from 'react-router-dom';
import {Bell, Flame, Swords, Trophy, Users} from 'lucide-react';
import {playerLabel} from '../PlayerNameLink';
import {renderUiMessage, useI18n} from '../../i18n';
import type {MessageKey, UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {getToken, onTokenChange} from '../../services/authToken';
import {arenasApi, clock, conferenceKey, controlLabel, secondsUntil} from '../../services/arenas';
import type {ArenaDetail, ArenaInfo} from '../../services/arenas';
import {ArenaLeague} from './ArenaLeague';
import {conferenceName, MatchBoards} from './ConferenceMatches';
import {arenaRows} from '../../services/tournamentResults';
import {markCelebrated, shouldCelebrate, TournamentCelebration} from '../tournaments/TournamentCelebration';
import {ArenaPodium, ScoreLine} from './ArenaPodium';
import {quietFailure, showFailure} from '../../services/failures';
import {everyWhileVisible} from '../../hooks/useTick';
import {useBackOverride} from '../nav/BackBar';
import {eventsApi, TIEBREAKS} from '../../services/events';
import type {Tiebreak} from '../../services/events';
import type {ArenaReturnState} from './ArenaReturnButton';
import {ArenaChat} from './ArenaChat';
import {groupArenas, shownArenas} from './arenaList';
import type {ArenaGroupKey} from './arenaList';
import {buttonClasses} from '../ui/Button';
import {Card} from '../ui';

// Polling period for "is there a game" (ms) while the player pressed "Play" and waits for a pair.
export const WAIT_POLL_MS = 2000;
// Refresh period of the arena page (ms): the table, the clock and the status.
const REFRESH_MS = 5000;

/** Current time in ms, refreshed every intervalMs, for countdowns (here and in ArenaGamePanel). */
export function useNow(intervalMs = 1000): number {
    const [now, setNow] = useState(() => Date.now());
    useEffect(() => {
        return everyWhileVisible(() => setNow(Date.now()), intervalMs);   // a countdown to look at (task 48.18)
    }, [intervalMs]);
    return now;
}

/** Arena name; withConference: false is the short one, for a narrow announcement in the lobby. */
export function arenaName(a: ArenaInfo, t: ReturnType<typeof useI18n>['t'], withConference = true): string {
    if (a.format === 'match') {
        return t('arenas.matchName', {home: conferenceName(a.conference, t), guest: conferenceName(a.opponent_conference, t)});
    }
    const base = a.format === 'swiss'
        ? t('arenas.swissName', {control: controlLabel(a), rounds: a.rounds ?? 0})
        : t(a.evening ? 'arenas.eveningName' : 'arenas.name', {control: controlLabel(a)});
    // The conference whose schedule the arena runs on (33.4).
    const key = withConference ? conferenceKey(a.conference) : null;
    const conference = key ? ` · ${t(`arenas.conferences.${key}`)}` : '';
    // Splitting an overfull arena (33.2).
    const division = (a.division ?? 1) > 1 ? ` · ${t('arenas.division', {n: a.division ?? 1})}` : '';
    return `${base}${conference}${division}`;
}

/** Arena time line by status: the start, a round, the last start and the end, finishing games. */
export function timing(a: ArenaInfo, now: number, t: ReturnType<typeof useI18n>['t']): string {
    if (a.status === 'scheduled') return t('arenas.startsIn', {time: clock(secondsUntil(a.starts_at, now))});
    if (a.status === 'running' && (a.format === 'swiss' || a.format === 'match')) return t('arenas.round', {round: a.current_round ?? 0, total: a.rounds ?? 0});
    if (a.status === 'running' && a.last_start_at) {
        return t('arenas.lastStartIn', {time: clock(secondsUntil(a.last_start_at, now)), end: clock(secondsUntil(a.ends_at, now))});
    }
    if (a.status === 'running') return t('arenas.endsIn', {time: clock(secondsUntil(a.ends_at, now))});
    // Fair end (33.1): after the last start, games are finished; the results are final when all games are played.
    if (a.status === 'closing' && (a.open_games ?? 0) > 0) return t('arenas.closingGames', {n: a.open_games ?? 0});
    if (a.status === 'closing') return t('arenas.closingTime', {time: clock(secondsUntil(a.ends_at, now))});
    return t('arenas.finished');
}

/** One row of the arenas list: the time control large on the left, the name with its conference under it, the time
 *  line and the player count on the right; a running arena has a brass edge. */
function ArenaListRow({arena: a, now}: {arena: ArenaInfo; now: number}) {
    const {t} = useI18n();
    const key = conferenceKey(a.conference);
    const division = (a.division ?? 1) > 1 ? t('arenas.division', {n: a.division ?? 1}) : '';
    const place = [key ? t(`arenas.conferences.${key}`) : '', division].filter(Boolean).join(' · ');
    const live = a.status === 'running' || a.status === 'closing';
    return (
        <li>
            <Link to={`/arenas/${a.id}`} data-testid={`arena-${a.id}`}
                  className={`grid grid-cols-[3.5rem_minmax(0,1fr)] sm:grid-cols-[3.5rem_minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 pl-2 pr-3 py-2 rounded-md border border-l-4 transition-colors ${live
                      ? 'bg-amber-950/40 border-amber-800/70 border-l-amber-500' : 'bg-acacia border-acacia-light/70 border-l-acacia-light/70'}
                      hover:border-amber-500 focus-visible:outline-2 focus-visible:outline-amber-300`}>
                <span className="row-span-2 sm:row-span-1 self-center text-center rounded bg-black/30 py-1 text-lg font-bold tabular-nums text-amber-200"
                      aria-hidden>{controlLabel(a)}</span>
                <span className="flex flex-col min-w-0">
                    <span className="font-bold truncate" data-testid={`arena-${a.id}-name`}>{arenaName(a, t, false)}</span>
                    {place && <span className="text-sm text-boxwood/75 truncate" data-testid={`arena-${a.id}-place`}>{place}</span>}
                </span>
                {/* Phone: one line under the name (timing, then players); wider: a right-hand column. */}
                <span className="flex flex-wrap items-center gap-x-3 sm:flex-col sm:items-end text-sm">
                    <span className={live ? 'text-amber-200' : 'text-boxwood/80'}>{timing(a, now, t)}</span>
                    <span className="flex items-center gap-1 text-boxwood/70" data-testid={`arena-${a.id}-players`}>
                        <Users size={14} aria-hidden/>{t('arenas.players', {n: a.players ?? 0})}
                    </span>
                </span>
            </Link>
        </li>
    );
}

/** List of current and upcoming arenas and the monthly league under it. */
export function ArenasPage() {
    const {t} = useI18n();
    const now = useNow();
    const [arenas, setArenas] = useState<ArenaInfo[]>([]);
    // Groups the player opened whole (arenaList.ts, GROUP_PREVIEW).
    const [expanded, setExpanded] = useState<ReadonlySet<ArenaGroupKey>>(new Set());
    const toggleGroup = (key: ArenaGroupKey) => setExpanded((prev) => {
        const next = new Set(prev);
        if (!next.delete(key)) next.add(key);
        return next;
    });
    useEffect(() => {
        arenasApi.list().then((r) => setArenas(r.arenas)).catch(showFailure('common.networkError'));
    }, []);
    return (
        <div className="w-full max-w-4xl xl:max-w-7xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="arenas-page">
            <header className="flex items-center gap-2">
                <Swords className="text-amber-400"/>
                <h1 className="text-2xl font-bold text-amber-200">{t('arenas.title')}</h1>
            </header>
            <p className="text-boxwood/85">{t('arenas.intro')}</p>
            <p className="text-sm text-boxwood/75" data-testid="arenas-conference-note">{t('arenas.conferenceNote')}</p>
            <Link to="/conferences" data-testid="conferences-link" className="self-start text-amber-300 hover:underline">{t('conferences.cta')}</Link>
            {groupArenas(arenas).map((group) => {
                const shown = shownArenas(group.key, group.arenas, expanded.has(group.key));
                const hidden = group.arenas.length - shown.length;
                return (
                    <section key={group.key} className="flex flex-col gap-2" data-testid={`arenas-group-${group.key}`}>
                        <h2 className="font-bold text-amber-200">{t(`arenas.groups.${group.key}`)}</h2>
                        {/* Two columns on a wide window, so a whole group is seen at once (owner request 19.12). */}
                        <ul className="grid gap-2 xl:grid-cols-2" data-testid={`arenas-group-${group.key}-list`}>
                            {shown.map((a) => <ArenaListRow key={a.id} arena={a} now={now}/>)}
                        </ul>
                        {(hidden > 0 || expanded.has(group.key)) && (
                            <button type="button" data-testid={`arenas-group-${group.key}-toggle`}
                                    className={buttonClasses('secondary', 'sm', 'self-start')} aria-expanded={hidden === 0}
                                    onClick={() => toggleGroup(group.key)}>
                                {hidden > 0 ? t('arenas.showAll', {n: group.arenas.length}) : t('arenas.showFewer')}
                            </button>
                        )}
                    </section>
                );
            })}
            <ArenaLeague/>
        </div>
    );
}

/** The player may look for a game now: joined, not withdrawn, a running timed arena (rounds are paired by the server). */
function canSearch(arena: ArenaDetail): boolean {
    return Boolean(arena.me?.joined && !arena.me.withdrawn && arena.status === 'running'
        && (arena.format ?? 'arena') === 'arena');
}

/** The names of every arena's own tie-breaks (src/services/arena.ARENA_TIEBREAKS). */
const ARENA_TIEBREAK_NAMES = {
    performance: 'arenas.tiebreakOrder.performance', fewer_games: 'arenas.tiebreakOrder.fewer_games',
    joined_first: 'arenas.tiebreakOrder.joined_first',
} as const satisfies Record<string, MessageKey>;

/**
 * Under the table: how equal points are decided, in the server's order (task 46.6) - a custom Swiss's own tie-breaks
 * (named as on its card), then the arena's. A code the catalog does not know is left out rather than shown raw.
 */
function ArenaTiebreakNote({codes}: {codes?: string[]}) {
    const {t} = useI18n();
    const names = (codes ?? []).flatMap((code) => {
        // Own keys only: `in` also sees the prototype's ("constructor"), task 39.94.
        if (Object.hasOwn(ARENA_TIEBREAK_NAMES, code)) return [t(ARENA_TIEBREAK_NAMES[code as keyof typeof ARENA_TIEBREAK_NAMES])];
        if ((TIEBREAKS as readonly string[]).includes(code)) return [t(`events.tiebreaks.${code as Tiebreak}`)];
        return [];
    });
    if (!names.length) return null;
    return <p className="mt-2 text-xs text-boxwood/80" data-testid="arena-tiebreaks">{t('arenas.tiebreakNote', {list: names.join(', ')})}</p>;
}

/** Single arena page: joining, "Play" (pair search by polling), a reminder, the table or a match, conference standings, the prize winner's celebration. */
export function ArenaPage() {
    const {t} = useI18n();
    const navigate = useNavigate();
    const now = useNow();
    const {arenaId = ''} = useParams<{ arenaId: string }>();
    const id = Number(arenaId);
    const [arena, setArena] = useState<ArenaDetail | null>(null);
    const [searching, setSearching] = useState(false);
    const [error, setError] = useState<UiMessage | null>(null);
    const searchingRef = useRef(false);
    const [celebrating, setCelebrating] = useState(false);
    // Back from a game (ArenaReturnButton): the page scrolls once to the player's own row, which is always marked.
    const location = useLocation();
    const returnState = location.state as ArenaReturnState | null;
    const fromGame = returnState?.fromGame === true;
    const autoSearch = returnState?.autoSearch === true;
    const scrolledRef = useRef(false);
    const celebrationKey = `arena-${id}`;
    // An arena of a player tournament goes back to the tournament's page, where it is entered and left (owner report 13.12.2026).
    const eventId = arena?.event_id ?? null;
    useBackOverride(eventId ? {to: `/events/${eventId}`, label: 'events.backToEvent'} : null);

    const load = useCallback(() => {
        arenasApi.get(id).then((data) => {
            // The player is in another split of this arena (33.2): their table and the "Play" button are there.
            if (data.me?.division_arena_id) {
                // The way back from a game (fromGame, autoSearch) goes on to the split.
                navigate(`/arenas/${data.me.division_arena_id}`, {replace: true, state: location.state});
                return;
            }
            setArena(data);
            // A game is already in progress (started in another tab or while the page waited): to the board.
            if (data.me?.current_game_id) navigate('/');
        }).catch((err) => setError(errorMessage(err, 'common.networkError')));
    }, [id, navigate, location.state]);

    // A finished arena no longer changes: the page stops polling it (task 39.13).
    const finished = arena?.status === 'finished';
    useEffect(() => {
        load();
    }, [load]);
    useEffect(() => {
        if (finished) return;
        return everyWhileVisible(load, REFRESH_MS);
    }, [load, finished]);

    // Back from a game (task 48.23): the search for the next opponent starts by itself. The router state is taken once
    // (replaced by fromGame alone), so a reload or a later visit does not start a search the player did not ask for.
    useEffect(() => {
        if (!autoSearch || !arena) return;
        navigate(location.pathname, {replace: true, state: {fromGame: true} satisfies ArenaReturnState});
        if (canSearch(arena)) setSearching(true);
    }, [autoSearch, arena, navigate, location.pathname]);

    useEffect(() => {
        if (!searching) return;
        searchingRef.current = true;
        const tick = () => arenasApi.ready(id).then((r) => {
            if (r.game_id && searchingRef.current) navigate('/');
        }).catch((err) => {
            const message = errorMessage(err, 'common.networkError');
            // "Too many requests" (task 43.12) is a pause, not the end of the search: the next tick asks again.
            if ('key' in message && message.key === 'serverErrors.rate_limited') return;
            setSearching(false);
            setError(message);
        });
        void tick();
        const timer = window.setInterval(tick, WAIT_POLL_MS);
        // A closed or left page leaves the line at once (task 41.38), so nobody is paired with a player who is gone; the
        // server also pairs only pages that asked within its PAGE_PRESENT_S. keepalive: the request outlives the page.
        const leave = () => {
            arenasApi.leaveWaiting(id, true).catch(quietFailure('arena-leave-waiting'));
        };
        window.addEventListener('pagehide', leave);
        return () => {
            searchingRef.current = false;
            window.clearInterval(timer);
            window.removeEventListener('pagehide', leave);
            leave();
        };
    }, [searching, id, navigate]);

    // Results screen (33.5, the table is 21.11): the results are final and the player played at least one game: once per arena.
    // The prize winner's place is from the server awards; for the others, the row with their name in the results table.
    const myName = arena?.me?.username;
    // A custom Swiss's tie-break columns (task 47.3), in its organiser's order as the server sent them.
    const tiebreakCodes = Object.keys(arena?.standings.find((s) => s.tiebreaks)?.tiebreaks ?? {})
        .filter((code): code is Tiebreak => (TIEBREAKS as readonly string[]).includes(code));
    const myRow = arena?.standings.find((s) => s.username === myName && s.games > 0);
    const podium = arena?.status === 'finished' ? arena.me?.podium_place ?? myRow?.place ?? null : null;
    useEffect(() => {
        if (podium !== null && shouldCelebrate(celebrationKey)) setCelebrating(true);
    }, [podium, celebrationKey]);
    const closeCelebration = useCallback(() => {
        markCelebrated(celebrationKey);
        setCelebrating(false);
    }, [celebrationKey]);

    if (!arena) return error ? <p role="alert" className="p-4 text-rose-300">{renderUiMessage(error, t)}</p> : null;

    const join = () => arenasApi.join(id).then((r) => {
        if (r.arena_id && r.arena_id !== id) navigate(`/arenas/${r.arena_id}`);
        else load();
    }).catch((err) => setError(errorMessage(err, 'common.networkError')));
    // Ending the search leaves the line (the search effect's cleanup sends leave-waiting).
    const stop = () => setSearching(false);
    // Leaving the arena (owner report 13.12.2026): a player tournament is left on its own page's terms (eventsApi).
    const leave = () => {
        setSearching(false);
        (arena?.event_id ? eventsApi.leave(arena.event_id) : arenasApi.leave(id)).then(load)
            .catch((err) => setError(errorMessage(err, 'common.networkError')));
    };
    const remind = (on: boolean) => (on ? arenasApi.remind(id) : arenasApi.forgetReminder(id))
        .then(load).catch((err) => setError(errorMessage(err, 'common.networkError')));

    // A "timed" arena (an unspecified format is it too): "Play" and finishing games; a Swiss event and a match run in rounds.
    const byTime = (arena.format ?? 'arena') === 'arena';
    // The standings are the page's main content (owner request 13.12.2026): they come right after the actions, the player's
    // own row is marked and its place is named above the table; the rules follow the table.
    const mine = myName ? arena.standings.find((s) => s.username === myName) : undefined;

    return (
        <div className="w-full max-w-4xl xl:max-w-7xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="arena-page">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h1 className="text-2xl font-bold text-amber-200">{arenaName(arena, t)}</h1>
                <span className="font-mono text-amber-300" data-testid="arena-timing">{timing(arena, now, t)}</span>
            </div>
            {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
            {getToken() && arena.status !== 'finished' && (
                <div className="flex flex-wrap items-center gap-3">
                    {!arena.me?.joined && arena.event_id && (
                        <Link to={`/events/${arena.event_id}`} data-testid="arena-event-link"
                              className={buttonClasses('primary', 'lg')}>{t('events.enterHere')}</Link>
                    )}
                    {!arena.me?.joined && !arena.event_id && (arena.format !== 'match' || arena.match?.entry_open) && (
                        <button type="button" onClick={() => void join()} data-testid="arena-join"
                                className={buttonClasses('primary', 'lg')}>{t('arenas.join')}</button>
                    )}
                    {arena.me?.withdrawn && !arena.event_id && (
                        <>
                            <span className="text-sm text-boxwood/80" data-testid="arena-left">{t('arenas.leftNote')}</span>
                            {arena.status !== 'closing' && <button type="button" onClick={() => void join()} data-testid="arena-come-back"
                                    className={buttonClasses('primary', 'lg')}>{t('arenas.comeBack')}</button>}
                        </>
                    )}
                    {canSearch(arena) && !searching && (
                        <button type="button" onClick={() => {
                            setError(null);
                            setSearching(true);
                        }} data-testid="arena-play" className={buttonClasses('primary', 'lg')}>{t('arenas.play')}</button>
                    )}
                    {searching && (
                        <>
                            <span className="animate-pulse" data-testid="arena-searching">{t('arenas.searching')}</span>
                            <button type="button" onClick={stop} className="text-sm text-amber-400 hover:underline">{t('arenas.stop')}</button>
                        </>
                    )}
                    {arena.me?.joined && !arena.me.withdrawn && arena.status === 'scheduled' && <span className="text-sm">{t('arenas.joinedWait')}</span>}
                    {arena.me?.joined && !arena.me.withdrawn && arena.format !== 'match' && (
                        <button type="button" data-testid={arena.event_id ? 'arena-event-leave' : 'arena-leave'} onClick={leave}
                                className="text-sm text-boxwood/80 hover:text-amber-300 hover:underline">
                            {t(arena.event_id ? 'events.leave' : 'arenas.leave')}
                        </button>
                    )}
                    {arena.event_id && arena.me?.withdrawn && (
                        <span className="text-sm text-boxwood/80" data-testid="arena-event-left">
                            {t('events.leftNote')}{' '}
                            <Link to={`/events/${arena.event_id}`} className="text-amber-400 hover:underline">{t('events.backToEvent')}</Link>
                        </span>
                    )}
                    {arena.status === 'scheduled' && !arena.me?.reminder && (
                        <button type="button" onClick={() => void remind(true)} data-testid="arena-remind"
                                className="flex items-center gap-1.5 px-3 py-2 rounded border border-amber-600 text-sm text-amber-200 hover:border-amber-400">
                            <Bell size={14}/> {t('arenas.remind')}
                        </button>
                    )}
                    {arena.status === 'scheduled' && arena.me?.reminder && (
                        <span className="flex flex-wrap items-center gap-2 text-sm" data-testid="arena-reminder-on">
                            <Bell size={14} className="text-amber-400"/> {t('arenas.reminderOn')}
                            <button type="button" onClick={() => void remind(false)} data-testid="arena-reminder-off"
                                    className="text-amber-400 hover:underline">{t('arenas.reminderOff')}</button>
                        </span>
                    )}
                    {arena.status === 'closing' && byTime && (
                        <span className="text-sm" data-testid="arena-closing">{t('arenas.pairingClosed')}</span>
                    )}
                    {arena.me?.joined && arena.status === 'running' && !byTime && <span className="text-sm" data-testid="swiss-waiting">{t('arenas.swissWaiting')}</span>}
                </div>
            )}
            {arena.match && <MatchBoards match={arena.match}/>}
            {!arena.match && arena.status === 'finished' && arena.summary && arena.standings.some((s) => s.games > 0) && (
                <ArenaPodium standings={arena.standings} summary={arena.summary}/>
            )}
            {/* A wide window puts the standings beside the chat, the rules and the conferences, so the whole arena is
                seen without scrolling the page (owner request 19.12); a narrow one keeps the chat right after the
                standings (owner request 13.12). */}
            <div className={arena.match ? 'contents' : 'flex flex-col gap-4 xl:grid xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] xl:items-start'}
                 data-testid="arena-body">
            {!arena.match && <section className="bg-acacia p-3 rounded-lg border border-acacia-light/70 overflow-x-auto">
                <h2 className="font-bold text-amber-200 mb-2 flex flex-wrap items-baseline justify-between gap-2">
                    <span className="flex items-center gap-1.5"><Trophy size={16}/> {t('arenas.standings')}</span>
                    {mine && (
                        <span className="text-sm font-semibold text-amber-100" data-testid="arena-my-place">
                            {t('arenas.myPlace', {place: mine.place ?? '', total: arena.standings.filter((s) => !s.bot).length, score: mine.score})}
                        </span>
                    )}
                </h2>
                {arena.standings.length === 0 ? <p className="text-sm text-boxwood/70">{t('arenas.empty')}</p> : (
                    <table className="data-table data-table-compact w-full text-sm" data-testid="arena-standings">
                        <thead>
                            <tr className="text-boxwood/70 text-left">
                                <th>#</th><th>{t('arenas.player')}</th><th className="text-right">{t('arenas.score')}</th>
                                {tiebreakCodes.map((code) => (
                                    <th key={code} className="text-right" title={t(`events.tiebreaks.${code}`)}>
                                        {t(`events.tiebreakShort.${code}`)}
                                    </th>
                                ))}
                                <th className="text-right">{t('arenas.games')}</th>
                                <th className="text-right">{t('arenas.performance')}</th>
                                <th className="text-right hidden sm:table-cell">{t('arenas.scoreLine')}</th>
                            </tr>
                        </thead>
                        <tbody>
                            {arena.standings.map((s) => (
                                <tr key={`${s.place}-${s.username ?? ''}`}
                                    {...(s === mine ? {
                                        ref: (row: HTMLTableRowElement | null) => {
                                            if (row && fromGame && !scrolledRef.current) {
                                                scrolledRef.current = true;
                                                row.scrollIntoView?.({block: 'center'});
                                            }
                                        },
                                        'data-testid': 'arena-my-row', 'aria-current': 'true' as const,
                                        className: 'bg-amber-900/35 font-semibold [&>td]:text-amber-50 shadow-[inset_3px_0_0_var(--color-amber-400)]',
                                    } : {})}>
                                    <td>{s.place ?? ''}</td>
                                    <td><div className="flex items-center gap-2">
                                        {!s.bot && s.username && <PresenceDot username={s.username} shape="stacked" className="w-16 shrink-0"/>}
                                        {playerLabel(s.username, t)}{s.bot && <> <BotMark size={14} label={t('common.botMark')}/></>} <span className="text-xs text-boxwood/60">{s.rating}{s.provisional && <span title={t('nav.provisional')}>?</span>}</span>
                                        {conferenceKey(s.conference) && (
                                            <span className="text-xs text-amber-300/80" data-testid={`arena-conf-${s.username}`}
                                                  title={t(`arenas.conferences.${conferenceKey(s.conference)!}`)}>
                                                {t(`arenas.conferenceShort.${conferenceKey(s.conference)!}`)}
                                            </span>
                                        )}
                                        {s.fire && <Flame size={14} className="text-orange-400" aria-label={t('arenas.fire')}/>}
                                    </div></td>
                                    <td className="text-right font-bold">{s.score}</td>
                                    {tiebreakCodes.map((code) => (
                                        <td key={code} className="text-right font-mono text-boxwood/80" data-testid={`arena-tb-${code}-${s.username}`}>
                                            {s.tiebreaks?.[code] ?? '—'}
                                        </td>
                                    ))}
                                    <td className="text-right font-mono text-boxwood/80">{s.games}</td>
                                    <td className="text-right font-mono text-boxwood/70" data-testid={`arena-perf-${s.username}`}>
                                        {s.performance ?? '—'}
                                    </td>
                                    <td className="text-right hidden sm:table-cell"><ScoreLine sheet={s.sheet ?? []} fire={s.fire_sheet} byes={s.bye_points}/></td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                )}
                {arena.standings.length > 0 && <ArenaTiebreakNote codes={arena.tiebreaks}/>}
            </section>}
            {/* The participants' chat comes right after the standings (owner request 13.12.2026). */}
            <div className={arena.match ? 'contents' : 'flex flex-col gap-4 min-w-0 xl:sticky xl:top-2'} data-testid="arena-side">
            {getToken() && !arena.match && <ArenaChat arenaId={id} live={arena.status !== 'finished'}/>}
            <p className="text-sm text-boxwood/80" data-testid="arena-rules">{t(arena.format === 'match' ? 'arenas.matchRules' : arena.format === 'swiss' ? 'arenas.swissRules' : 'arenas.rules')}</p>
            {arena.berserk && <p className="text-sm text-boxwood/80" data-testid="arena-berserk-rule">{t('arenas.berserkRule')}</p>}
            {!arena.match && (arena.conferences ?? []).length > 0 && (
                <section className="bg-acacia p-3 rounded-lg border border-acacia-light/70 overflow-x-auto">
                    <h2 className="font-bold text-amber-200 mb-2 flex flex-wrap items-baseline justify-between gap-2">
                        <span>{t('arenas.conferenceStandings')}</span>
                        <Link to="/conferences" className="text-sm font-normal text-amber-400 hover:underline">{t('conferences.title')}</Link>
                    </h2>
                    <table className="data-table w-full text-sm" data-testid="arena-conferences">
                        <thead>
                            <tr className="text-boxwood/70 text-left">
                                <th>#</th><th>{t('conferences.conference')}</th>
                                <th className="text-right">{t('arenas.score')}</th>
                                <th className="text-right">{t('arenas.conferenceCounted')}</th>
                            </tr>
                        </thead>
                        <tbody>
                            {(arena.conferences ?? []).map((row, index) => (
                                <tr key={row.conference}>
                                    <td>{index + 1}</td>
                                    <td>{conferenceKey(row.conference) ? t(`arenas.conferences.${conferenceKey(row.conference)!}`) : row.conference}</td>
                                    <td className="text-right font-bold">{row.score}</td>
                                    <td className="text-right font-mono text-boxwood/80">{row.counted}/{row.players}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </section>
            )}
            </div>
            </div>
            {celebrating && podium !== null && (
                <TournamentCelebration place={podium} title={arenaName(arena, t)}
                                       size={arena.standings.filter((s) => s.games > 0 && !s.bot).length} onClose={closeCelebration}
                                       rows={arenaRows(arena.standings, myName)} detailLabel={t('celebration.perfShort')}/>
            )}
        </div>
    );
}

/** The current (or nearest) arena of the schedule, null until the server answers or when there is none. */
function useCurrentArena(onError: (err: unknown) => unknown): ArenaInfo | null {
    const [arena, setArena] = useState<ArenaInfo | null>(null);
    useEffect(() => {
        arenasApi.current().then((r) => setArena(r.arena)).catch(onError);
    }, []); // eslint-disable-line react-hooks/exhaustive-deps -- asked once per mount
    return arena;
}

/**
 * "Tournament now" in the New game window (task 48.24, step 2b): the current or nearest arena in one click, or the arena
 * list while the server names none. A failed request only leaves the list link: the card is a shortcut, not a page.
 */
export function TournamentNowCard() {
    const {t} = useI18n();
    const now = useNow();
    const arena = useCurrentArena(quietFailure('tournament now card'));
    return (
        <Card to={arena ? `/arenas/${arena.id}` : '/arenas'} testId="new-game-who-tournament" icon={<Trophy size={22}/>}
              title={t('newGame.tournament')}
              description={arena ? `${arenaName(arena, t, false)} - ${timing(arena, now, t)}` : t('newGame.tournamentText')}/>
    );
}

/**
 * "You are in the arena X: another game pauses it" (task 48.24, step 3; owner decision 16.12.2026 - allowed, with a
 * warning). Shown where another game starts: the New game window and the bot tournament pages. The player's running
 * arena comes from GET /arenas/mine, asked at mount and on every change of the session; a guest asks nothing, a failed
 * request shows nothing (the warning is a hint).
 */
export function ArenaPauseNotice() {
    const {t} = useI18n();
    const [arena, setArena] = useState<ArenaInfo | null>(null);
    // Asked again when the session changes: a page opened directly mounts before the session is restored. Only the
    // answer to the newest ask counts, and none after unmount: a late answer for a session that has since ended (a
    // sign-out) must not show the warning (cold audit 16.12).
    useEffect(() => {
        let latest = 0;
        const ask = (token: string | null) => {
            const n = ++latest;
            if (!token) {
                setArena(null);
                return;
            }
            arenasApi.mine().then((r) => {
                if (n === latest) setArena(r.arena);
            }).catch(quietFailure('arena pause notice'));
        };
        ask(getToken());
        const unsubscribe = onTokenChange(ask);
        return () => {
            latest += 1;
            unsubscribe();
        };
    }, []);
    if (!arena) return null;
    return (
        <div role="note" data-testid="arena-pause-notice"
             className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md border border-amber-600/60 bg-amber-950/60 px-3 py-2 text-sm text-amber-100">
            <span className="flex-1 min-w-48">{t('arenas.pauseNotice', {arena: arenaName(arena, t, false)})}</span>
            <Link to={`/arenas/${arena.id}`} data-testid="arena-pause-back" className={buttonClasses('secondary', 'sm')}>
                <Swords size={14}/> {t('arenas.backToArena')}
            </Link>
        </div>
    );
}

/** Lobby announcement: the current (or nearest) arena. */
export function ArenaBanner() {
    const {t} = useI18n();
    const now = useNow();
    const arena = useCurrentArena(showFailure('common.networkError'));
    if (!arena) return null;
    return (
        <Link to={`/arenas/${arena.id}`} data-testid="arena-banner"
              // One line (owner bug report 19.12.2026: the hall's lobby needs the height); a long name or time gives way.
              className="flex items-center gap-2 px-1 pb-1.5 text-xs text-boxwood/75 hover:text-amber-200 transition min-w-0">
            <span className="flex items-center gap-1 font-semibold text-amber-200/90 truncate"><Swords size={13} className="shrink-0"/> {arenaName(arena, t, false)}</span>
            <span className="ml-auto truncate text-right">{timing(arena, now, t)}</span>
        </Link>
    );
}
