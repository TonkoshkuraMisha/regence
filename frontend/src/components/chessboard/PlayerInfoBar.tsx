// --- FILE: frontend/src/components/chessboard/PlayerInfoBar.tsx ---
// Player bar above and below the board (narrow screen, as wide as the board) or at the top and the bottom of the right column
// beside it (wide screen, as wide as the column; owner decision 29.11): avatar, name, rating (with the change after a game), berserk mark, captured pieces,
// material advantage and clock (low time - red, an alarm sign, a pulse while it runs; task 36.9). Markup only, all numbers come from Chessboard: name and rating from the match_found event
// (in a bot game, from the bot profile), rating change from game_over, time from the useClock hook, captured pieces
// and advantage are computed from the position (calculateMaterialBalance).

import type {GamePlayer} from './types';
import {PlayerMarks} from '../PlayerMarks';
import {AlarmClock, Zap} from 'lucide-react';
import {formatTime, isLowTime} from './hooks/useClock';
import {useMediaQuery} from './hooks/useMediaQuery';
import {NARROW_SIDE_COLUMN_QUERY} from './boardUtils';
import {useI18n} from '../../i18n';
import type {HistoricalBotProfile} from '../../config/champions';

export interface PlayerInfoBarProps {
    /** Width of the board the bar stands above or below; undefined means the bar fills its container (beside the board). */
    boardWidthPx?: number;
    isResizing: boolean;
    /** Avatar of a historical bot instead of the default pawn placeholder, when the bot plays this side. */
    botProfile: HistoricalBotProfile | null;
    isWhiteSide: boolean;
    /** Label when no game is in progress yet (free analysis); set by the caller because it differs for the top/bottom bar. */
    idleLabel: string;
    /** A game (PvP/bot/spectating) is in progress; otherwise idleLabel and a time preview are shown instead of the clock. */
    showGameInfo: boolean;
    playerInfo: GamePlayer;
    /** The player played "berserk" in an arena game (33.3): half the time without increment. */
    berserk?: boolean;
    /** The game has just ended and the server sent a rating change (may be absent for a particular side). */
    hasRatingInfo: boolean;
    ratingDelta?: number;
    /** Icons of the opponent's pieces captured by this side; empty in a game from a non-standard starting position. */
    capturedSymbols: string[];
    /** This side's material advantage in pawns; 0 means no advantage, the badge is not shown. */
    advantage: number;
    timeMs: number;
    /** The bar shows a clock (a correspondence game has none: its deadline is in its controls, task 48.36). */
    clock?: boolean;
    /** This side's clock is running now (task 36.9): low time then pulses, unless the player asked for less motion. */
    running?: boolean;
    /** The player's place in the tournament of an arena game, shown as "#N" (owner request 19.12.2026); null - none. */
    arenaPlace?: number | null;
}

/**
 * Player bar above/below the board: avatar, name, rating (with the change after a game), captured
 * pieces, material advantage and clock. Used mirrored for the top and bottom side.
 */
/** A bar narrower than this (px) is compact: the rating on the second line and a narrower clock. */
export const COMPACT_BAR_PX = 420;

export function PlayerInfoBar({
    boardWidthPx, isResizing, botProfile, isWhiteSide, idleLabel, showGameInfo, playerInfo,
    hasRatingInfo, ratingDelta, capturedSymbols, advantage, timeMs, clock = true, running = false, berserk = false, arenaPlace = null,
}: PlayerInfoBarProps) {
    const {t} = useI18n();
    const low = showGameInfo && isLowTime(timeMs);
    // A small board (a narrow window or a board made small): the rating moves to the second line and the clock narrows,
    // so the name has room - on a 280 px board "A. Hi…" and "Hun…" were all that showed (production 06.12.2026).
    // The same in the narrow side column of the wide layout (1280-1535 px, task 48.41): a long name was broken over three
    // lines there ("Kosh_f / rom_V / orlon") - it is shown in full, never cut (44.6), so it gets the room instead.
    const inNarrowColumn = useMediaQuery(NARROW_SIDE_COLUMN_QUERY);
    const compact = boardWidthPx !== undefined ? boardWidthPx < COMPACT_BAR_PX : inNarrowColumn;
    // A game without ratings (a correspondence game) names its players with no rating pill.
    const ratingBadge = showGameInfo && playerInfo.rating !== '' && (
        <span
            className="text-xs px-1.5 py-0.5 rounded bg-black/45 text-amber-400 border border-amber-600/25 flex items-center gap-1 font-mono shrink-0"
            title={playerInfo.provisional ? t('nav.provisional') : undefined}>
            {/* "?" while the rating is provisional (task 46.6), as in the header and on the profile. */}
            {playerInfo.rating}{playerInfo.provisional ? '?' : ''}
            {hasRatingInfo && typeof ratingDelta === 'number' && (
                <span className={Number(ratingDelta) >= 0 ? 'text-emerald-400' : 'text-red-400'}>
                    ({Number(ratingDelta) >= 0 ? `+${ratingDelta}` : ratingDelta})
                </span>
            )}
        </span>
    );
    return (
        // translate="no": the browser's page translator must not wrap the clock and the rating - React then updates a
        // node the page no longer shows and the clock looks frozen (production 06.12.2026, a phone with Chrome translation).
        <div
            translate="no"
            style={boardWidthPx === undefined ? undefined : {width: `${boardWidthPx}px`}}
            data-testid="player-bar"
            className={`${boardWidthPx === undefined ? 'w-full' : ''} bg-acacia-dark/60 px-2 py-0.5 rounded-xl flex justify-between items-center text-boxwood-light shrink-0 ${isResizing ? 'transition-none' : 'transition-colors'}`}
        >
            <div className="flex items-center gap-2.5 min-w-0">
                {botProfile ? (
                    <img loading="eager"
                        src={botProfile.avatar}
                        alt={botProfile.name}
                        onError={(e) => {
                            const img = e.target as HTMLImageElement;
                            if (!img.src.endsWith(botProfile.fallbackAvatar)) {
                                img.src = botProfile.fallbackAvatar;
                            }
                        }}
                        className="w-8 h-8 rounded-full object-cover shrink-0"
                    />
                ) : (
                    <div
                        className={`w-8 h-8 rounded-full flex items-center justify-center font-bold text-lg shrink-0 ${
                            isWhiteSide ? 'bg-boxwood text-acacia-dark' : 'bg-acacia text-amber-200'
                        }`}
                    >
                        {isWhiteSide ? '♙' : '♟'}
                    </div>
                )}
                <div className="min-w-0">
                    <div className="font-bold text-sm sm:text-base flex items-center gap-2 leading-tight">
                        <span className="wrap-anywhere" data-testid="player-bar-name">
                            {showGameInfo ? playerInfo.username : idleLabel}
                        </span>
                        {/* Not a link during a game: a click must not take the player away from the board. */}
                        {showGameInfo && <PlayerMarks sponsor={playerInfo.sponsor} podium={playerInfo.podium} bot={playerInfo.bot} link={false}/>}
                        {!compact && ratingBadge}
                        {showGameInfo && berserk && (
                            <span role="img" aria-label={t('board.berserk')} title={t('board.berserk')}
                                  data-testid="berserk-mark" className="shrink-0 text-orange-400">
                                <Zap size={15} aria-hidden="true"/>
                            </span>
                        )}
                    </div>
                    <div className="flex items-center gap-1.5 text-xs text-amber-200/90 min-h-[14px] leading-none">
                        {compact && ratingBadge}
                        {/* On the second line, so the name keeps its room next to the rating and its change. */}
                        {showGameInfo && arenaPlace !== null && (
                            <span title={t('arenas.placeTitle')} data-testid="player-bar-place"
                                  className="font-mono font-bold text-amber-300 shrink-0">#{arenaPlace}</span>
                        )}
                        <span className="tracking-tight truncate">{capturedSymbols.join('')}</span>
                        {advantage > 0 && (
                            <span className="text-[12px] font-mono font-bold px-1.5 rounded bg-amber-900/60 text-amber-300">
                                +{advantage}
                            </span>
                        )}
                    </div>
                </div>
            </div>
            {/* The clock belongs to a game: on the free board a "03:00" meant nothing (29.11). The bar keeps its height
                without it: the avatar is as tall as the clock. */}
            {showGameInfo && clock && (
                <div data-testid="player-clock" data-low-time={low || undefined}
                    className={`${compact ? 'px-2 text-base min-w-[84px]' : 'px-3 text-lg sm:text-xl min-w-[116px] sm:min-w-[124px]'} py-0.5 rounded-lg font-mono font-bold shrink-0 text-center flex items-center justify-center gap-1.5 ${low
                        ? `bg-rose-950/90 text-rose-300 ring-2 ring-rose-500 ${running ? 'motion-safe:animate-pulse' : ''}`
                        : 'bg-room-dark/80 text-amber-400'}`}>
                    {/* Low time is not told by colour alone (WCAG 1.4.1): an alarm sign and its name for screen readers. */}
                    {low && <AlarmClock size={18} aria-label={t('board.lowTime')}/>}
                    {formatTime(timeMs)}
                </div>
            )}
        </div>
    );
}
