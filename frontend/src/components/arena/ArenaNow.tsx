// --- FILE: frontend/src/components/arena/ArenaNow.tsx ---
// The arena pieces the rest of the site shows, kept apart from the arena pages (ArenaPages.tsx, loaded with their routes)
// because the board's first load carries them: the lobby announcement ArenaBanner (LobbyPanel.tsx), "Tournament now" of the
// New game window (TournamentNowCard, NewGameDialog.tsx), the "another game pauses your arena" warning (ArenaPauseNotice,
// that window and the tournament tab strip), and the arena's name and time line (arenaName, timing, useNow) that the pages
// and the panel beside an arena game (ArenaGamePanel.tsx) share.
// Data: arenasApi.current (GET /arenas/current) and arenasApi.mine (GET /arenas/mine); the server computes the arena state.
import {useEffect, useState} from 'react';
import {Link} from 'react-router-dom';
import {Swords, Trophy} from 'lucide-react';
import {useI18n} from '../../i18n';
import {getToken, onTokenChange} from '../../services/authToken';
import {arenasApi, clock, conferenceKey, controlLabel, secondsUntil} from '../../services/arenas';
import type {ArenaInfo} from '../../services/arenas';
import {conferenceName} from './ConferenceMatches';
import {quietFailure, showFailure} from '../../services/failures';
import {everyWhileVisible} from '../../hooks/useTick';
import {buttonClasses} from '../ui/Button';
import {Card} from '../ui';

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
              // One line (owner bug report 19.12.2026: the hall's lobby needs the height). The time gives way first and keeps
              // its full text in a tooltip; the name keeps its room up to 60 % of the line (in the 320 px column of task 48.41
              // "Arena 3+2" was cut to "Arena 3").
              className="flex items-center gap-2 px-1 pb-1.5 text-xs text-boxwood/75 hover:text-amber-200 transition min-w-0">
            <span className="flex items-center gap-1 font-semibold text-amber-200/90 truncate shrink-0 max-w-[60%]"><Swords size={13} className="shrink-0"/> {arenaName(arena, t, false)}</span>
            <span className="ml-auto truncate text-right" title={timing(arena, now, t)}>{timing(arena, now, t)}</span>
        </Link>
    );
}
