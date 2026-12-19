// --- FILE: frontend/src/components/arena/ArenaGamePanel.tsx ---
// The tournament beside the board (owner request 19.12.2026, after the reference sites: "no way back after the game, no
// place in the standings"). During and after an arena game the board's left column shows the tournament instead of the
// hall: its name (a link to its page) and its time, the player's place, the score against this opponent in the
// tournament (me.versus of the server), the standings around the player - the top rows, the rows next to the player and
// the opponent's row - and, in a second tab, the tournament chat (ArenaChat).
// Data: GET /arenas/{id} (arenasApi.get), at once and then while the tab is visible - every POLL_MS, and every
// AFTER_GAME_POLL_MS for AFTER_GAME_FAST_MS after the game's end, when the result moves the places (a player who stays on
// the finished board then drops back to POLL_MS). The places go up to the board (onPlaces) only when they change, for the
// "#N" beside the players' names (PlayerInfoBar). Chessboard loads it lazily (the board's first load does not carry it)
// and mounts it anew for every game, so no place of an earlier game shows.
import {useCallback, useEffect, useRef, useState} from 'react';
import {Link} from 'react-router-dom';
import {Flame, MessageSquare, Trophy} from 'lucide-react';
import {useI18n} from '../../i18n';
import {arenasApi} from '../../services/arenas';
import type {ArenaDetail, ArenaStanding} from '../../services/arenas';
import {everyWhileVisible} from '../../hooks/useTick';
import {quietFailure} from '../../services/failures';
import {NAME_WRAP, playerLabel} from '../PlayerNameLink';
import {BotMark} from '../PlayerMarks';
import {SegmentedControl} from '../ui';
import {arenaName, timing, useNow} from './ArenaPages';
import {ArenaChat} from './ArenaChat';
import {matchScore} from './ConferenceMatches';

// The board's way back to the tournament travels in this chunk too (Chessboard loads both lazily).
export {ArenaReturnButton} from './ArenaReturnButton';

/** How often the panel asks for the tournament during the game, ms: the places move only with other games' results. */
export const POLL_MS = 10_000;
/** How often right after the game, ms: the player's own result is about to move their place. */
export const AFTER_GAME_POLL_MS = 3_000;
/** How long after the game the panel asks that often, ms; then back to POLL_MS. */
export const AFTER_GAME_FAST_MS = 12_000;
/** The leading rows always shown. */
const TOP_ROWS = 3;
/** Rows shown on each side of the player's own row. */
const NEAR_ROWS = 2;

/** The panel's two tabs. */
type PanelTab = 'standings' | 'chat';

/** Places by name, for the "#N" beside the board's player bars; null - a house bot, which takes no place. */
export type ArenaPlaces = Record<string, number | null>;

/**
 * The rows of a long table the panel shows, in order: the top TOP_ROWS, NEAR_ROWS around each of the named players (the
 * player and the opponent); null marks rows left out between them. A short table is shown whole.
 */
export function shownRows(standings: ArenaStanding[], names: (string | null | undefined)[]): (ArenaStanding | null)[] {
    const keep = new Set<number>();
    for (let i = 0; i < Math.min(TOP_ROWS, standings.length); i++) keep.add(i);
    for (const name of names) {
        const at = name ? standings.findIndex((s) => s.username === name) : -1;
        if (at < 0) continue;
        for (let i = Math.max(0, at - NEAR_ROWS); i <= Math.min(standings.length - 1, at + NEAR_ROWS); i++) keep.add(i);
    }
    const rows: (ArenaStanding | null)[] = [];
    let last = -1;
    for (const i of [...keep].sort((a, b) => a - b)) {
        if (i > last + 1) rows.push(null);
        rows.push(standings[i]);
        last = i;
    }
    if (last < standings.length - 1) rows.push(null);
    return rows;
}

interface Props {
    arenaId: number;
    /** The opponent of the game on the board: their row is marked, and the score against them is shown. */
    opponent: string;
    /** The game has ended: the panel asks more often, the result is about to move the places. */
    finished: boolean;
    onPlaces: (places: ArenaPlaces) => void;
}

export default function ArenaGamePanel({arenaId, opponent, finished, onPlaces}: Props) {
    const {t} = useI18n();
    const now = useNow();
    const [arena, setArena] = useState<ArenaDetail | null>(null);
    const [tab, setTab] = useState<PanelTab>('standings');
    const load = useCallback(() => {
        arenasApi.get(arenaId).then(setArena).catch(quietFailure('arena-game-panel'));
    }, [arenaId]);
    const [settled, setSettled] = useState(false);
    useEffect(() => {
        setSettled(false);
        if (!finished) return;
        const timer = window.setTimeout(() => setSettled(true), AFTER_GAME_FAST_MS);
        return () => window.clearTimeout(timer);
    }, [finished]);
    useEffect(load, [load, finished]);
    useEffect(() => everyWhileVisible(load, finished && !settled ? AFTER_GAME_POLL_MS : POLL_MS), [load, finished, settled]);
    // The board re-renders on new places only: a poll that changed nothing leaves it alone.
    const sentPlaces = useRef('');
    useEffect(() => {
        if (!arena) return;
        const places: ArenaPlaces = {};
        for (const row of arena.standings) if (row.username) places[row.username] = row.place;
        const key = JSON.stringify(places);
        if (key === sentPlaces.current) return;
        sentPlaces.current = key;
        onPlaces(places);
    }, [arena, onPlaces]);

    if (!arena) return null;
    const myName = arena.me?.username;
    const mine = myName ? arena.standings.find((s) => s.username === myName) : undefined;
    const versus = arena.me?.versus;
    const people = arena.standings.filter((s) => !s.bot).length;
    return (
        <section className="flex-1 min-h-[250px] flex flex-col gap-2 bg-black/25 rounded-lg p-2" data-testid="arena-game-panel">
            <div className="flex flex-wrap items-baseline justify-between gap-x-2">
                <Link to={`/arenas/${arenaId}`} data-testid="arena-game-panel-link"
                      className="font-bold text-amber-200 hover:underline flex items-center gap-1.5 min-w-0">
                    <Trophy size={16} className="shrink-0"/> <span className="truncate">{arenaName(arena, t)}</span>
                </Link>
                <span className="font-mono text-sm text-amber-300" data-testid="arena-game-panel-timing">{timing(arena, now, t)}</span>
            </div>
            {mine && (
                <p className="text-sm font-semibold text-amber-100" data-testid="arena-game-panel-place">
                    {t('arenas.myPlace', {place: mine.place ?? '', total: people, score: mine.score})}
                </p>
            )}
            {versus && versus.username === opponent && (
                <p className="text-sm text-boxwood-light" data-testid="arena-game-panel-versus">
                    {t('arenas.versus', {name: opponent, mine: matchScore(versus.mine), theirs: matchScore(versus.theirs)})}
                </p>
            )}
            <SegmentedControl<PanelTab> stretch label={t('arenas.standings')} value={tab} onChange={setTab} testIdPrefix="arena-game-panel-tab"
                              options={[{id: 'standings', label: t('arenas.standings'), icon: <Trophy size={14}/>},
                                        {id: 'chat', label: t('arenas.chat.title'), icon: <MessageSquare size={14}/>}]}/>
            {tab === 'standings' ? (
                <table className="data-table w-full text-sm" data-testid="arena-game-panel-standings">
                    <tbody>
                        {shownRows(arena.standings, [myName, opponent]).map((s, i) => s === null ? (
                            <tr key={`gap-${i}`} aria-hidden="true"><td colSpan={3} className="text-center text-boxwood/50">…</td></tr>
                        ) : (
                            <tr key={`${s.place}-${s.username ?? i}`}
                                {...(s === mine ? {'data-testid': 'arena-game-panel-my-row', 'aria-current': 'true' as const,
                                    className: 'bg-amber-900/35 font-semibold [&>td]:text-amber-50 shadow-[inset_3px_0_0_var(--color-amber-400)]'}
                                    : s.username === opponent ? {'data-testid': 'arena-game-panel-opponent-row',
                                        className: 'shadow-[inset_3px_0_0_var(--color-boxwood)]'} : {})}>
                                <td className="w-8 font-mono">{s.place ?? ''}</td>
                                <td><span className="flex items-center gap-1.5 min-w-0">
                                    <span className={`min-w-0 ${NAME_WRAP}`}>{playerLabel(s.username, t)}</span>
                                    {s.bot && <BotMark size={13} label={t('common.botMark')}/>}
                                    {s.fire && <Flame size={13} className="text-orange-400 shrink-0" aria-label={t('arenas.fire')}/>}
                                </span></td>
                                <td className="text-right font-bold">{s.score}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            ) : (
                <ArenaChat arenaId={arenaId} live={arena.status !== 'finished'}/>
            )}
        </section>
    );
}
