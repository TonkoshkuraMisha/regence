// --- FILE: frontend/src/components/arena/ArenaPages.tsx ---
// Arenas (task 17.2): /arenas shows current and upcoming arenas; /arenas/:id shows the table, joining and "Play". While the player waits for
// a pair, the page shows the "Pairing - be ready" banner with its "Pause" and repeats "Play" every WAIT_POLL_MS - an answer
// that only means the server is away for a moment (an update restarting nginx, SEARCH_PAUSE_KEYS) does not end the search
// unless SEARCH_PATIENCE_TICKS of them come in a row, so an update does not stop a tournament (22.12.2026); a paused player
// (that "Pause" or the game's own) sees a note until "Play"; as soon as a game is created, a jump to the main board (it
// picks up the game in progress by itself). Arenas run on the conference
// schedule (33.4): the name includes the conference; for an arena that has not started, "remind before the start". Conference standings
// (33.6): the player's conference is in the table, under the table are the conference points in this arena. Under the arena list is the
// monthly arena league (33.5, ArenaLeague.tsx). To an arena prize winner (the place from the server awards, me.podium_place) the page shows once
// the prize winner's celebration, the same as after tournaments (TournamentCelebration). A conference match (format
// 'match', ConferenceMatches.tsx): instead of a table, the score and boards; there is no "Play": the round games start by themselves.
// Data: services/arenas.ts, arenasApi (GET /api/v1/arenas, /arenas/current, /arenas/{id}; POST join, ready, remind,
// leave-waiting); the whole arena state is computed by the server (src/services/arena.py), the client only shows and polls.
// Beside the table (task 48.34): the tournament chat, the top boards of a running arena under it (ArenaTopBoards.tsx), then
// the rules as short points (arenaRules.ts, task 48.33); a click on a name opens the player's games (ArenaPlayerCard.tsx).
// Routes are App.tsx (loaded with them); the pieces other pages show (ArenaBanner, TournamentNowCard, ArenaPauseNotice, the name and
// time line) are ArenaNow.tsx, in the board's first load. Entry is open to any registered player, with no strength thresholds.

import {BotMark} from '../PlayerMarks';
import {PresenceDot} from '../PresenceDot';
import {useCallback, useEffect, useRef, useState} from 'react';
import {Link, useLocation, useNavigate, useParams} from 'react-router-dom';
import {Bell, Flame, Pause, Swords, Trophy, Users} from 'lucide-react';
import {playerLabel} from '../PlayerNameLink';
import {renderUiMessage, useI18n} from '../../i18n';
import {arenaRuleKeys} from './arenaRules';
import {ArenaPlayerCard} from './ArenaPlayerCard';
import {ArenaTopBoards} from './ArenaTopBoards';
import type {MessageKey, UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {getToken} from '../../services/authToken';
import {arenasApi, conferenceKey, controlLabel} from '../../services/arenas';
import {arenaName, timing, useNow} from './ArenaNow';
import type {ArenaDetail, ArenaInfo} from '../../services/arenas';
import {ArenaLeague} from './ArenaLeague';
import {MatchBoards} from './ConferenceMatches';
import {arenaRows} from '../../services/tournamentResults';
import {TournamentCelebration} from '../tournaments/TournamentCelebration';
import {markCelebrated, shouldCelebrate} from '../tournaments/celebrationMarks';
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
import {TOURNAMENT_PAGE_WIDTH} from '../nav/pageWidths';

// Polling period for "is there a game" (ms) while the player pressed "Play" and waits for a pair.
export const WAIT_POLL_MS = 2000;
// An answer that means "the server is not there right now", not "you may not" (owner decision of 22.12.2026, an update
// must not stop a tournament): no connection and a gateway error without the server's code - an update restarts nginx
// (scripts/deploy/update.sh) - the server busy, too many requests (task 43.12) and an update's handover. The search
// goes on through it: the next tick asks again.
const SEARCH_PAUSE_KEYS: ReadonlySet<string> = new Set([
    'common.noConnection', 'common.networkError', 'serverErrors.db_busy', 'serverErrors.rate_limited',
    'serverErrors.server_draining',
]);
// How many such answers in a row the search outlasts (about a minute at WAIT_POLL_MS): an update's gap is a few seconds
// (CI's production stack job holds it under 5 s), a server away for longer ends the search with the error.
export const SEARCH_PATIENCE_TICKS = 30;
// Refresh period of the arena page (ms): the table, the clock and the status.
export const REFRESH_MS = 5000;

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
        <div className={`w-full ${TOURNAMENT_PAGE_WIDTH['/arenas']} mx-auto p-3 flex flex-col gap-4 text-boxwood-light`} data-testid="arenas-page">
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
    // The player paused the search on this page ("Pause" in the banner); arriving by the game's own "Pause" is fromGame.
    const [pausedHere, setPausedHere] = useState(false);
    // Joined from this page (owner report 28.12.2026: "I joined and nobody ever paired me" - the search waited for a
    // second press of "Play"): joining is asking to play, as on the reference site, so the search starts as soon as the
    // arena allows it (at once in a running arena, at its start in a scheduled one while the page is open). A reload or
    // a later visit does not start a search the player did not ask for (task 41.38).
    // The arena the join was for (the server may seat the player in a split of a full arena, another id): another
    // arena's page in the same mounted component - a banner or conference link - does not start a search (review 48.43).
    const [joinedFor, setJoinedFor] = useState<number | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const searchingRef = useRef(false);
    const [celebrating, setCelebrating] = useState(false);
    // The player whose card is open (a click on a name in the table, task 48.34); null - none.
    const [cardFor, setCardFor] = useState<string | null>(null);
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
        if (joinedFor === null || joinedFor !== id || arena?.id !== id || !canSearch(arena)) return;
        setJoinedFor(null);
        setSearching(true);
    }, [joinedFor, id, arena]);

    useEffect(() => {
        if (!searching) return;
        searchingRef.current = true;
        let pausedTicks = 0;
        const tick = () => arenasApi.ready(id).then((r) => {
            pausedTicks = 0;
            if (r.game_id && searchingRef.current) navigate('/');
        }).catch((err) => {
            const message = errorMessage(err, 'common.networkError');
            if ('key' in message && SEARCH_PAUSE_KEYS.has(message.key) && ++pausedTicks <= SEARCH_PATIENCE_TICKS) return;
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
        setError(null);
        setPausedHere(false);
        // Also when the server seats the player in a split of a full arena (its own id): the page stays mounted on the
        // new route, and the search starts once the split's own data allows it (review of 48.43).
        setJoinedFor(r.arena_id ?? id);
        if (r.arena_id && r.arena_id !== id) navigate(`/arenas/${r.arena_id}`);
        else load();
    }).catch((err) => setError(errorMessage(err, 'common.networkError')));
    // Pausing leaves the line (the search effect's cleanup sends leave-waiting); "Play" goes on.
    const pause = () => {
        setJoinedFor(null);
        setSearching(false);
        setPausedHere(true);
    };
    // Paused (owner request 19.12.2026, after the reference site): in the arena and free to play, but not looking - by
    // the banner's "Pause" or the game's own "Pause" link (fromGame without autoSearch).
    const paused = canSearch(arena) && !searching && (pausedHere || fromGame);
    // Leaving the arena (owner report 13.12.2026): a player tournament is left on its own page's terms (eventsApi).
    const leave = () => {
        setJoinedFor(null);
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
            {searching && (
                // "Pairing - be ready" (owner request 19.12.2026, after the reference site): the search is the page's
                // loudest line while it lasts, with its "Pause" at hand.
                <div role="status" data-testid="arena-ready-banner"
                     className="flex flex-wrap items-center gap-3 rounded-lg border-2 border-amber-500 bg-amber-950/70 px-4 py-3">
                    <Swords size={26} className="shrink-0 animate-pulse text-amber-300"/>
                    <div className="flex-1 min-w-48">
                        <p className="text-lg font-bold text-amber-200" data-testid="arena-searching">{t('arenas.searching')}</p>
                        <p className="text-sm text-boxwood/85">{t('arenas.searchingHint')}</p>
                    </div>
                    <button type="button" onClick={pause} data-testid="arena-pause-search" className={buttonClasses('secondary', 'lg')}>
                        <Pause size={16}/> {t('arenas.pause')}
                    </button>
                </div>
            )}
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
                            setPausedHere(false);
                            setSearching(true);
                        }} data-testid="arena-play" className={buttonClasses('primary', 'lg')}>{t('arenas.play')}</button>
                    )}
                    {paused && <span className="text-sm text-boxwood/85" data-testid="arena-paused">{t('arenas.pausedNote')}</span>}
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
                                        {/* Every row keeps the status slot - a bot's or a hidden status's stays empty - so the
                                            names stand in one column (owner request 23.12.2026). */}
                                        <span className="w-16 shrink-0 flex" data-testid="arena-status-slot">
                                            {!s.bot && s.username && <PresenceDot username={s.username}/>}
                                        </span>
                                        {/* A name opens the player's games here (task 48.34); a hidden child has no name to open. */}
                                        {s.username
                                            ? <button type="button" className="text-left hover:underline focus-visible:underline"
                                                title={t('arenas.playerCard.open', {name: s.username})}
                                                onClick={() => setCardFor(s.username)} data-testid="arena-player-open">{s.username}</button>
                                            : playerLabel(s.username, t)}
                                        {s.bot && <> <BotMark size={14} label={t('common.botMark')}/></>} <span className="text-xs text-boxwood/60">{s.rating}{s.provisional && <span title={t('nav.provisional')}>?</span>}</span>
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
            {/* The leaders' games live, right under the chat (task 48.34). */}
            {!arena.match && <ArenaTopBoards arenaId={id} live={arena.status === 'running'}/>}
            {/* The rules as short points, not one paragraph (task 48.33, arenaRules.ts). */}
            <section className="bg-acacia p-3 rounded-lg border border-acacia-light/70" data-testid="arena-rules">
                <h2 className="font-bold text-amber-200 mb-2">{t('arenas.rulesTitle')}</h2>
                <ul className="list-disc pl-5 space-y-1 text-sm text-boxwood/90">
                    {arenaRuleKeys(arena.format, Boolean(arena.berserk)).map((key) => (
                        <li key={key} data-testid={key === 'arenas.ruleItems.berserk' ? 'arena-berserk-rule' : undefined}>{t(key)}</li>
                    ))}
                </ul>
            </section>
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
            <ArenaPlayerCard arenaId={id} username={cardFor} onClose={() => setCardFor(null)}/>
            {celebrating && podium !== null && (
                <TournamentCelebration place={podium} title={arenaName(arena, t)}
                                       size={arena.standings.filter((s) => s.games > 0 && !s.bot).length} onClose={closeCelebration}
                                       rows={arenaRows(arena.standings, myName)} detailLabel={t('celebration.perfShort')}/>
            )}
        </div>
    );
}
