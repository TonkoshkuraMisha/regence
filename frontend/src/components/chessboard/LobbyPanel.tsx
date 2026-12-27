// --- FILE: frontend/src/components/chessboard/LobbyPanel.tsx ---
// "Lobby / Live" tab: open player challenges that can be accepted, and games in progress now, for spectating.
// At the top is an announcement of the nearest arena. Both lists arrive as props from the useGameSocket hook, which polls the
// server every 1.5 s: GET /profile/matchmaking/queue (challenges) and GET /profile/games/live (games). Chessboard takes
// one's own challenge out of the list and passes it as ownEntry: it is shown first, marked as the player's own and
// without an Accept button - proof that the challenge is published and others see it (owner's remark of 06.12.2026);
// it is counted in the tab and not hidden by the filter. One cannot accept a challenge or start spectating while one's
// own game against a human is in progress.
// Under the tabs is the filter by game type (time-control category and rated/casual, rules in lobbyFilter.ts); it
// applies to both lists, and the tab counters show what passes it. Under the games a link leads to the Watch page, where
// the games of players against bots are shown (they have no game id to spectate by; owner's report of 11.12.2026).
// Rows are one line where the column allows (owner bug report 19.12.2026: two-line cards left a laptop screen one row
// of the list), so as many challenges and games as possible are in view without scrolling.
// A rated challenge of another player shows what accepting would change the viewer's rating by - win / draw / loss, the
// server's numbers (task 53.13) - compact, so the row stays one line; the words are its title and screen-reader text.
// Every person's name - a challenger, a player of a live game, never a bot - carries the status dot (PresenceDot, task 44.1): a stale challenge
// of a player who has left shows a grey ring.

import {useState} from 'react';
import {Link} from 'react-router-dom';
import {Radio, Play, Eye, Swords} from 'lucide-react';
import {ArenaBanner} from '../arena/ArenaNow';
import {BotMark} from '../PlayerMarks';
import {NameWithStatus} from '../PresenceDot';
import type {LiveGameItem, QueuePlayer, RatingStakes} from './types';
import {formatRatingDelta} from '../../services/profile';
import {useI18n} from '../../i18n';
import {
    isLobbyFilterActive, LOBBY_CATEGORIES, LOBBY_RATED_MODES, matchesLobbyFilter, NO_LOBBY_FILTER, readLobbyFilter,
    saveLobbyFilter, type LobbyFilter,
} from './lobbyFilter';

const CHIP = 'px-1.5 py-0.5 rounded text-xs font-bold transition cursor-pointer';
const CHIP_ON = 'bg-amber-700 text-amber-100';
const CHIP_OFF = 'bg-black/30 text-boxwood/70 hover:text-amber-200';

/** Two rows of chips: time-control category and rated/casual. */
function LobbyFilterBar({filter, onChange}: {filter: LobbyFilter; onChange: (next: LobbyFilter) => void}) {
    const {t} = useI18n();
    return (
        <div className="flex flex-col gap-1 mb-1.5 shrink-0" role="group" aria-label={t('lobby.filter')}>
            <div className="flex flex-wrap gap-1">
                {LOBBY_CATEGORIES.map((category) => (
                    <button
                        key={category}
                        type="button"
                        aria-pressed={filter.category === category}
                        onClick={() => onChange({...filter, category})}
                        className={`${CHIP} ${filter.category === category ? CHIP_ON : CHIP_OFF}`}
                    >
                        {category === 'all' ? t('lobby.filterAll') : t(`ratingCategory.${category}`)}
                    </button>
                ))}
            </div>
            <div className="flex flex-wrap gap-1">
                {LOBBY_RATED_MODES.map((mode) => (
                    <button
                        key={mode}
                        type="button"
                        aria-pressed={filter.rated === mode}
                        onClick={() => onChange({...filter, rated: mode})}
                        className={`${CHIP} ${filter.rated === mode ? CHIP_ON : CHIP_OFF}`}
                    >
                        {t(`lobby.filterRated.${mode}`)}
                    </button>
                ))}
            </div>
        </div>
    );
}

export interface LobbyPanelProps {
    lobbyTab: 'lobby' | 'live';
    onLobbyTabChange: (tab: 'lobby' | 'live') => void;
    queuePlayers: QueuePlayer[];
    liveGames: LiveGameItem[];
    isSearching: boolean;
    gameId: number | null;
    gameOverResult: string | null;
    /** Accepts a challenge by its ticket (task 39.214a). */
    onAcceptChallenge: (ticket: string) => void;
    onSpectateGame: (gameId: number) => void;
    /** The player's own open challenge as the server publishes it (the row others get); null - none. */
    ownEntry?: QueuePlayer | null;
}

/**
 * The viewer's rating change for a win, a draw and a loss: "+15/+5/-5" in green, plain and red - without spaces, so on a
 * phone it still fits beside the challenge line - and in words for the title and screen readers.
 */
function Stakes({stakes}: { stakes: RatingStakes }) {
    const {t} = useI18n();
    const [win, draw, loss] = [stakes.win, stakes.draw, stakes.loss].map(formatRatingDelta);
    const words = t('lobby.stakes', {win, draw, loss});
    return (
        <span className="text-xs font-mono whitespace-nowrap text-boxwood/75" data-testid="lobby-stakes" title={words}>
            <span aria-hidden="true">
                <span className="text-emerald-400">{win}</span>/{draw}/<span className="text-red-400">{loss}</span>
            </span>
            <span className="sr-only">{words}</span>
        </span>
    );
}

/** "Lobby/Live" tab: open matchmaking challenges and the list of PvP games in progress now. */
export function LobbyPanel({
    lobbyTab, onLobbyTabChange, queuePlayers, liveGames, isSearching, gameId, gameOverResult,
    onAcceptChallenge, onSpectateGame, ownEntry = null,
}: LobbyPanelProps) {
    const {t, rich} = useI18n();
    const [filter, setFilter] = useState<LobbyFilter>(readLobbyFilter);
    const changeFilter = (next: LobbyFilter) => {
        setFilter(next);
        saveLobbyFilter(next);
    };
    const shownPlayers = queuePlayers.filter((p) => matchesLobbyFilter(p, filter));
    const shownGames = liveGames.filter((lg) => matchesLobbyFilter(lg, filter));
    // The list is not empty, the filter hid everything: say so and offer to show all.
    const hiddenByFilter = (lobbyTab === 'lobby' ? queuePlayers : liveGames).length > 0 && isLobbyFilterActive(filter);
    const filteredOut = (
        <div className="h-full flex flex-col items-center justify-center gap-2 p-4 text-boxwood/60 text-center text-xs sm:text-sm">
            <span>{t('lobby.filteredOut')}</span>
            <button type="button" onClick={() => changeFilter(NO_LOBBY_FILTER)} className={`${CHIP} ${CHIP_OFF}`}>
                {t('lobby.filterReset')}
            </button>
        </div>
    );
    return (
        <div className="flex-1 min-h-0 bg-acacia-dark rounded-md border border-amber-900/50 p-2 flex flex-col shadow-inner">
            {/* Arena announcement (17.2). */}
            <ArenaBanner/>
            <div className="grid grid-cols-2 gap-1.5 p-1 bg-black/40 rounded border border-amber-900/40 mb-1.5 shrink-0">
                <button
                    type="button"
                    onClick={() => onLobbyTabChange('lobby')}
                    data-testid="lobby-tab-lobby"
                    className={`py-1 px-2 rounded text-xs font-bold flex items-center justify-center gap-1.5 whitespace-nowrap min-w-0 transition cursor-pointer ${
                        lobbyTab === 'lobby'
                            ? 'bg-amber-700 text-amber-100 shadow'
                            : 'text-boxwood/70 hover:text-amber-200'
                    }`}
                >
                    <Swords size={13}/>
                    <span>{t('lobby.challenges')}</span>
                    <span className="text-xs font-mono px-1.5 rounded bg-black/40">{shownPlayers.length + (ownEntry ? 1 : 0)}</span>
                </button>
                <button
                    type="button"
                    onClick={() => onLobbyTabChange('live')}
                    data-testid="lobby-tab-live"
                    className={`py-1 px-2 rounded text-xs font-bold flex items-center justify-center gap-1.5 whitespace-nowrap min-w-0 transition cursor-pointer ${
                        lobbyTab === 'live'
                            ? 'bg-amber-700 text-amber-100 shadow'
                            : 'text-boxwood/70 hover:text-amber-200'
                    }`}
                >
                    <Radio size={13} className={shownGames.length > 0 ? 'text-emerald-400 animate-pulse' : ''}/>
                    <span>{t('lobby.live')}</span>
                    <span className="text-xs font-mono px-1.5 rounded bg-black/40">{shownGames.length}</span>
                </button>
            </div>
            <LobbyFilterBar filter={filter} onChange={changeFilter}/>

            <div
                className="flex-1 min-h-0 overflow-y-auto space-y-1 text-sm [&::-webkit-scrollbar]:w-1.5 [&::-webkit-scrollbar-thumb]:bg-amber-900/50">
                {lobbyTab === 'lobby' && ownEntry && (
                    <div data-testid="lobby-own-challenge"
                         className="px-2 py-1 bg-emerald-950/40 rounded-md border border-emerald-600/60 flex flex-wrap items-baseline gap-x-2">
                        <span className="text-emerald-300 text-xs font-bold">{t('lobby.ownChallenge')}</span>
                        <span className="text-amber-300 font-bold text-sm">
                            {ownEntry.username || t('lobby.unknownPlayer')} ({t('lobby.you')})
                        </span>
                        <div className="text-xs text-boxwood/75 font-mono">
                            {t('lobby.challengeLine', {
                                rating: ownEntry.rating,
                                base: Math.round(ownEntry.base_time_ms / 60000),
                                inc: (ownEntry.increment_ms || 0) / 1000,
                            })}
                            {ownEntry.rated === false && (
                                <span className="ml-1.5 px-1.5 rounded bg-sky-900/60 text-sky-200 font-sans">
                                    {t('lobby.casualBadge')}
                                </span>
                            )}
                        </div>
                    </div>
                )}
                {lobbyTab === 'lobby' ? (
                    shownPlayers.length === 0 ? (hiddenByFilter ? filteredOut : (
                        <div className={`${ownEntry ? 'py-4' : 'h-full'} flex flex-col items-center justify-center p-4 text-boxwood/60 text-center text-xs sm:text-sm`}>
                            <span>
                                {isSearching
                                    ? t('lobby.waiting')
                                    : t('lobby.empty')}
                            </span>
                        </div>
                    )) : (
                        shownPlayers.map((p) => (
                            <div
                                key={p.ticket}
                                className="px-2 py-1 bg-black/45 rounded-md border border-amber-600/30 flex justify-between items-center gap-2 hover:border-amber-500/60 transition"
                            >
                                <div className="min-w-0 flex flex-wrap items-baseline gap-x-2">
                                    <span className="text-amber-300 font-bold text-sm wrap-anywhere">
                                        {p.hidden ? t('common.hiddenPlayer')
                                            : <NameWithStatus username={p.username}>{p.username || t('lobby.unknownPlayer')}</NameWithStatus>}
                                    </span>
                                    <div className="text-xs text-boxwood/75 font-mono">
                                        {t('lobby.challengeLine', {
                                            // A hidden child's rating is "?" alone; a provisional one is the number and "?" (46.6).
                                            rating: p.rating == null ? '?' : `${p.rating}${p.provisional ? '?' : ''}`,
                                            base: Math.round(p.base_time_ms / 60000),
                                            inc: (p.increment_ms || 0) / 1000,
                                        })}
                                        {p.rated === false && (
                                            <span className="ml-1.5 px-1.5 rounded bg-sky-900/60 text-sky-200 font-sans">
                                                {t('lobby.casualBadge')}
                                            </span>
                                        )}
                                    </div>
                                    {p.stakes && <Stakes stakes={p.stakes}/>}
                                </div>
                                <button
                                    type="button"
                                    disabled={!!gameId && !gameOverResult}
                                    onClick={() => onAcceptChallenge(p.ticket)}
                                    className="px-2.5 py-1 bg-emerald-800 hover:bg-emerald-700 disabled:opacity-40 text-emerald-100 rounded text-xs font-bold transition flex items-center gap-1.5 shrink-0 shadow cursor-pointer"
                                >
                                    <Play size={13}/> {t('lobby.accept')}
                                </button>
                            </div>
                        ))
                    )
                ) : (<>
                    {shownGames.length === 0 ? (hiddenByFilter ? filteredOut : (
                        <div className="h-full flex flex-col items-center justify-center p-4 text-boxwood/60 text-center text-xs sm:text-sm">
                            <span>{t('lobby.noLiveGames')}</span>
                        </div>
                    )) : (
                        shownGames.map((lg) => (
                            <div
                                key={lg.game_id}
                                className="px-2 py-1 bg-black/45 rounded-md border border-amber-600/30 flex justify-between items-center hover:border-amber-500/60 transition gap-2"
                            >
                                <div className="min-w-0 flex flex-wrap items-baseline gap-x-2 leading-snug">
                                    <div className="text-boxwood/50 font-bold wrap-anywhere text-sm">
                                        {rich('board.versus', {
                                            white: <span key="white" className="text-amber-200"><NameWithStatus username={lg.white_bot ? null : lg.white_username}>{lg.white_username || t('common.white')}</NameWithStatus>{lg.white_bot && <> <BotMark size={13} label={t('common.botMark')}/></>}</span>,
                                            black: <span key="black" className="text-amber-200"><NameWithStatus username={lg.black_bot ? null : lg.black_username}>{lg.black_username || t('common.black')}</NameWithStatus>{lg.black_bot && <> <BotMark size={13} label={t('common.botMark')}/></>}</span>,
                                        })}
                                    </div>
                                    <div className="text-xs text-boxwood/75 font-mono">
                                        {Math.round(lg.base_time_ms / 60000)}+{(lg.increment_ms || 0) / 1000} •
                                        👁 {lg.spectators_count}
                                        {lg.is_rated === false && (
                                            <span className="ml-1.5 px-1.5 rounded bg-sky-900/60 text-sky-200 font-sans">
                                                {t('lobby.casualBadge')}
                                            </span>
                                        )}
                                    </div>
                                </div>
                                <button
                                    type="button"
                                    disabled={!!gameId && !gameOverResult}
                                    onClick={() => onSpectateGame(lg.game_id)}
                                    className="px-2.5 py-1 bg-amber-800 hover:bg-amber-700 disabled:opacity-40 text-amber-100 rounded text-xs font-bold transition flex items-center gap-1.5 shrink-0 shadow cursor-pointer"
                                >
                                    <Eye size={13}/> {t('lobby.watch')}
                                </button>
                            </div>
                        ))
                    )}
                    {/* Games against bots run in their players' browsers: they are watched on the Watch page. */}
                    <Link to="/watch" data-testid="lobby-bot-games-link"
                          className="text-center text-xs text-amber-300/90 hover:text-amber-200 underline py-1">
                        {t('lobby.botGamesLink')}
                    </Link>
                </>)}
            </div>
        </div>
    );
}
