// --- FILE: frontend/src/components/Profile.tsx ---
// Player page (/profile/:username): ratings by category, a rating graph over played games (a point
// opens the game), results and game history, achievements and the club title, the club ladder, tournament history,
// posts, subscription and challenge; for the player themselves also the skill map. Data is GET /api/v1/profile/<name> (the profile and
// the ladder), /stats (results over all games), /games (in pages of GAMES_PAGE_SIZE), /rating-history; the rating
// history is taken from values saved by the server when games finished. The graph's axis labels (a day once, or the
// time when all games are from one day) - ratingChartAxis.ts. Route is App.tsx. The new header of task 44.2
// (profile/ProfileHero.tsx) stands next to the old one behind ?look=new until the owner compares them.

import {useState, useEffect} from 'react';
import {useParams, Link, useNavigate, useSearchParams} from 'react-router-dom';
import {ratingAxis, type AxisPoint} from './ratingChartAxis';
import {
    LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer
} from 'recharts';
import {
    Trophy,
    Swords,
    Calendar,
    Download,
    Crosshair,
    Target
} from 'lucide-react';
import {API_BASE_URL} from '../config/api';
import {gameDisplayDate} from '../services/gameDates';
import {errorMessage} from '../services/apiErrors';
import {formatRatingDelta, profileApi} from '../services/profile';
import type {PlayerStats, ProfileGame, RatingCategory, RatingPoint, UserProfile} from '../services/profile';
import {dayKey, formatDate, getLanguage, renderUiMessage, useI18n, type Language} from '../i18n';
import type {UiMessage} from '../i18n';
import {displayPlayerName} from '../config/players';
import {PlayerNameLink} from './PlayerNameLink';
import {ProfileSocial} from './social/ProfileSocial';
import {ProfilePosts} from './social/FeedPage';
import {PlayerMarks} from './PlayerMarks';
import {ActivityCalendar} from './profile/ActivityCalendar';
import {ProfileHero} from './profile/ProfileHero';
import {PlayerAvatar} from './PlayerAvatar';
import {TournamentHistory} from './tournaments/TournamentHistory';
import {Achievements} from './social/Achievements';
import {SkillMap} from './SkillMap';
import {quietFailure} from '../services/failures';
import {buttonClasses} from './ui/Button';

// Mapping of a profile field to a time control category, in display order.
const RATING_CATEGORIES: Array<{ key: 'bullet_rating' | 'blitz_rating' | 'rapid_rating' | 'classical_rating'; category: RatingCategory }> = [
    {key: 'bullet_rating', category: 'bullet'},
    {key: 'blitz_rating', category: 'blitz'},
    {key: 'rapid_rating', category: 'rapid'},
    {key: 'classical_rating', category: 'classical'},
];

// Categories the rating graph switches between.
const CHART_CATEGORIES: RatingCategory[] = ['bullet', 'blitz', 'rapid', 'classical'];
// Arena trophy colour by place.
const MEDAL_COLORS = {gold: 'text-amber-300', silver: 'text-slate-300', bronze: 'text-orange-400'} as const;

// How many history games are loaded per request.
const GAMES_PAGE_SIZE = 30;

// The profile's new header (task 44.2) stands next to the old one until the owner compares them (rule 9 of CLAUDE.md):
// /profile/<name>?look=new shows it. After the owner's yes it becomes the only header and this switch goes.
const LOOK_PARAM = 'look';
const NEW_LOOK = 'new';

/** Rating graph point: the rating after a game, the change from it and a link to the game. */
export interface RatingChartPoint extends AxisPoint {
    /** Position on the horizontal axis: one step per game (ratingChartAxis.ts labels it). */
    seq: number;
    /** null - a forfeit (no game): the point leads to its tournament instead. */
    game_id: number | null;
    /** The tournament of a forfeit point. */
    tournament_id?: number;
    rating: number;
    delta: number;
    /** Tooltip: the date and time the game finished. */
    fullDate: string;
}

/** Prepares a graph point: axis and tooltip labels in the interface language. */
export function toRatingChartPoint(
    point: RatingPoint, language: Language = getLanguage(), seq: number = 0,
): RatingChartPoint {
    return {
        seq,
        game_id: point.game_id,
        ...(point.kind === 'forfeit' && point.tournament_id !== undefined ? {tournament_id: point.tournament_id} : {}),
        rating: point.rating,
        delta: point.delta,
        dayKey: dayKey(point.finished_at),
        date: formatDate(language, point.finished_at, 'day'),
        time: formatDate(language, point.finished_at, 'time'),
        fullDate: formatDate(language, point.finished_at, 'longTime'),
    };
}

/** Graph tooltip: when the game was played, the rating after it and the change from it. */
export function RatingTooltip({active, payload}: {
    active?: boolean;
    payload?: Array<{ payload: RatingChartPoint }>;
}) {
    const {t} = useI18n();
    const point = active ? payload?.[0]?.payload : undefined;
    if (!point) return null;
    const deltaColor = point.delta > 0 ? 'text-emerald-400' : point.delta < 0 ? 'text-red-400' : 'text-boxwood/60';
    return (
        <div className="bg-room-dark border border-acacia-light rounded-lg px-3 py-2 text-sm font-sans shadow-heavy">
            <div className="text-boxwood/70 text-xs">{point.fullDate}</div>
            <div className="font-bold text-amber-400 font-mono">
                {point.rating} <span className={deltaColor}>({formatRatingDelta(point.delta)})</span>
            </div>
            {point.game_id === null && <div className="text-[12px] text-boxwood-light" data-testid="chart-forfeit">{t('profile.chartForfeit')}</div>}
            <div className="text-[12px] text-boxwood/50 mt-0.5">
                {t(point.game_id === null ? 'profile.chartOpenTournament' : 'profile.chartOpenHint')}
            </div>
        </div>
    );
}

/**
 * A graph point from which a game can be opened. Recharts passes into its point element
 * the coordinates and point data (payload).
 */
export function RatingDot({cx, cy, payload, r = 4, active = false, onSelect, onSelectTournament}: {
    cx?: number;
    cy?: number;
    payload?: RatingChartPoint;
    r?: number;
    active?: boolean;
    onSelect: (gameId: number) => void;
    /** A forfeit point (no game) opens its tournament. */
    onSelectTournament?: (tournamentId: number) => void;
}) {
    const {t} = useI18n();
    if (cx === undefined || cy === undefined || !payload) return null;
    const {game_id: gameId, tournament_id: tournamentId} = payload;
    const select = gameId !== null ? () => onSelect(gameId)
        : tournamentId !== undefined ? () => onSelectTournament?.(tournamentId) : undefined;
    return (
        <circle
            cx={cx}
            cy={cy}
            r={r}
            fill={active ? '#fbbf24' : '#1A120B'}
            stroke="#fbbf24"
            strokeWidth={2}
            style={{cursor: 'pointer'}}
            role="link"
            aria-label={t(gameId === null ? 'profile.chartPointForfeit' : 'profile.chartPoint',
                {date: payload.fullDate, rating: payload.rating})}
            data-game-id={gameId ?? undefined}
            onClick={select}
        />
    );
}

/** Category with the most rated games: its graph is shown first. */
function mostPlayedCategory(stats: PlayerStats | null): RatingCategory {
    let best: RatingCategory = 'blitz';
    let bestCount = 0;
    for (const key of CHART_CATEGORIES) {
        const count = stats?.rated_games?.[key] ?? 0;
        if (count > bestCount) {
            best = key;
            bestCount = count;
        }
    }
    return best;
}

/** Player profile page by the name from the address; loading the profile, results, games and rating history. */
export default function Profile() {
    const {t, language, date} = useI18n();
    const {targetUsername} = useParams<{ targetUsername: string }>();
    const navigate = useNavigate();
    const [searchParams] = useSearchParams();
    const newLook = searchParams.get(LOOK_PARAM) === NEW_LOOK;
    const [profile, setProfile] = useState<UserProfile | null>(null);
    const [games, setGames] = useState<ProfileGame[]>([]);
    const [gamesTotal, setGamesTotal] = useState(0);
    const [gamesPage, setGamesPage] = useState(0);
    const [stats, setStats] = useState<PlayerStats | null>(null);
    const [chartCategory, setChartCategory] = useState<RatingCategory>('blitz');
    const [ratingPoints, setRatingPoints] = useState<RatingPoint[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<UiMessage | null>(null);

    // The profile and results are loaded once per player.
    useEffect(() => {
        if (!targetUsername) return;
        let cancelled = false;

        const fetchProfileData = async () => {
            setLoading(true);
            setError(null);
            setGamesPage(0);
            setStats(null);
            setRatingPoints([]);
            try {
                const profileData = await profileApi.get(targetUsername);
                if (cancelled) return;
                setProfile(profileData);

                // Results are computed on the server over all games, not over the loaded page; the page works without them.
                const statsData = await profileApi.stats(targetUsername).catch(quietFailure('profile stats'));
                if (cancelled) return;
                if (statsData && typeof statsData.total === 'number') {
                    setStats(statsData);
                    setChartCategory(mostPlayedCategory(statsData));
                } else {
                    setChartCategory('blitz');
                }
            } catch (err) {
                if (!cancelled) setError(errorMessage(err, 'profile.loadFailed'));
            } finally {
                if (!cancelled) setLoading(false);
            }
        };

        fetchProfileData();
        return () => {
            cancelled = true;
        };
    }, [targetUsername]);

    // Game history page.
    useEffect(() => {
        if (!targetUsername) return;
        let cancelled = false;
        profileApi.games(targetUsername, GAMES_PAGE_SIZE, gamesPage * GAMES_PAGE_SIZE)
            .then((data) => {
                if (cancelled) return;
                setGames(data?.items || []);
                setGamesTotal(typeof data?.total === 'number' ? data.total : (data?.items?.length ?? 0));
            })
            .catch(() => {
                if (!cancelled) setGames([]);
            });
        return () => {
            cancelled = true;
        };
    }, [targetUsername, gamesPage]);

    // Rating history of the selected category: values saved by the server after each game.
    useEffect(() => {
        if (!targetUsername) return;
        let cancelled = false;
        profileApi.ratingHistory(targetUsername, chartCategory)
            .then((data) => {
                if (!cancelled) setRatingPoints(Array.isArray(data?.points) ? data.points : []);
            })
            .catch(() => {
                if (!cancelled) setRatingPoints([]);
            });
        return () => {
            cancelled = true;
        };
    }, [targetUsername, chartCategory]);

    if (loading) {
        return (
            <div className="flex flex-col items-center justify-center w-full h-full text-boxwood-light font-serif">
                <div className="animate-spin text-amber-500 mb-4"><Swords size={40}/></div>
                <div>{t('profile.loading')}</div>
            </div>
        );
    }

    if (error || !profile) {
        return (
            <div className="bg-red-950/80 border border-red-800 p-6 rounded text-red-200 text-center font-serif">
                <h2 className="text-xl font-bold mb-2">{t('common.error')}</h2>
                <p>{error ? renderUiMessage(error, t) : t('profile.loadFailed')}</p>
                <Link to="/" className="mt-4 inline-block text-amber-400 hover:underline">{t('common.home')}</Link>
            </div>
        );
    }

    const totalGames = stats?.total ?? gamesTotal;
    const wins = stats?.wins ?? 0;
    const draws = stats?.draws ?? 0;
    const losses = stats?.losses ?? 0;
    const winRate = totalGames > 0 ? Math.round((wins / totalGames) * 100) : 0;

    const chartData = ratingPoints.map((point, seq) => toRatingChartPoint(point, language, seq));
    const axis = ratingAxis(chartData);
    const openGame = (gameId: number) => navigate(`/game/${gameId}`);
    const openTournament = (tournamentId: number) => navigate(`/tournaments/${tournamentId}`);
    const totalPages = Math.max(1, Math.ceil(gamesTotal / GAMES_PAGE_SIZE));

    // The sections under the header, the same in both looks; the new header has the arena trophies in its line of totals.
    const sections = (withTrophies: boolean) => (
        <>
            <ActivityCalendar username={profile.username}/>
            <Achievements username={profile.username}/>
            <SkillMap username={profile.username}/>
            <TournamentHistory username={profile.username}/>
            {withTrophies && profile.arena_trophies && profile.arena_trophies.gold + profile.arena_trophies.silver + profile.arena_trophies.bronze > 0 && (
                <div className="bg-room-dark border border-amber-900/60 px-3 py-2.5 rounded shadow-inner flex items-center gap-4"
                     data-testid="profile-arena-trophies">
                    <div className="text-boxwood/70 text-xs flex-1">{t('profile.arenaTrophies')}</div>
                    {(['gold', 'silver', 'bronze'] as const).map((medal) => (
                        <span key={medal} className={`flex items-center gap-1 font-mono font-bold ${MEDAL_COLORS[medal]}`}
                              title={t(`profile.medals.${medal}`)} data-testid={`profile-trophy-${medal}`}>
                            <Trophy size={14} aria-label={t(`profile.medals.${medal}`)}/>{profile.arena_trophies![medal]}
                        </span>
                    ))}
                </div>
            )}
            <ProfilePosts username={profile.username}/>
            {profile.ladder && profile.ladder.games > 0 && (
                <div className="bg-room-dark border border-amber-900/60 px-3 py-2.5 rounded shadow-inner flex items-center justify-between gap-3"
                     data-testid="profile-ladder">
                    <div className="text-boxwood/70 text-xs  ">{t('profile.ladder')}</div>
                    <div className="flex-1 h-1.5 rounded bg-black/50 overflow-hidden">
                        <div className="h-full bg-amber-500"
                             style={{width: `${Math.round((Math.min(profile.ladder.step, profile.ladder.total) / profile.ladder.total) * 100)}%`}}/>
                    </div>
                    <div className="font-mono text-amber-300 text-sm"
                         title={t('profile.ladderStep', {step: Math.min(profile.ladder.step, profile.ladder.total), total: profile.ladder.total})}>
                        {Math.min(profile.ladder.step, profile.ladder.total)}/{profile.ladder.total}
                    </div>
                    <div className="text-xl font-mono font-bold text-amber-400">{profile.ladder.rating}</div>
                </div>
            )}
        </>
    );

    return (
        <div className="w-full max-w-6xl flex flex-col gap-6 font-serif">
            {newLook ? (
                <>
                    <ProfileHero profile={profile} stats={stats} totals={{games: totalGames, wins, draws, losses, winRate}}/>
                    <div className="flex flex-col gap-4">{sections(false)}</div>
                </>
            ) : (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                <div
                    className="bg-acacia-dark border border-amber-900/40 p-6 rounded shadow-heavy flex flex-col items-center justify-center text-center relative overflow-hidden">
                    <PlayerAvatar username={profile.username} avatar={profile.avatar} sponsor={profile.sponsor} presence
                                  className="w-24 h-24 rounded-lg shadow-inner border-2 border-amber-600/40 mb-3 z-10"/>
                    {/* A long name (up to 30 characters, without spaces) wraps inside the card: on a tablet the column is narrow,
                        and the name on one line stuck out past its edges. */}
                    <h1 className="text-3xl font-bold text-amber-200 z-10 max-w-full break-all">
                        {displayPlayerName(profile.username, t)} <PlayerMarks sponsor={profile.sponsor} podium={profile.podium} size={26}/>
                    </h1>
                    <ProfileSocial username={profile.username} kidMode={profile.kid_mode}/>

                    <div className="flex items-center gap-2 mt-3 text-boxwood-light/80 text-sm z-10">
                        <Calendar size={16} className="text-amber-600"/>
                        {t('profile.memberSince', {date: date(profile.created_at, 'long')})}
                    </div>
                </div>

                <div className="md:col-span-2 flex flex-col gap-4">
                    {/* The ratings and the results first: what a visitor opens a profile for (visual pass, step 17 - on a
                        phone they sat below the calendar, every achievement, the skill map and the posts). */}
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                        {RATING_CATEGORIES.map(({key, category}) => (
                            <div
                                key={key}
                                className="bg-room-dark border border-amber-900/60 px-3 py-2.5 rounded shadow-inner flex flex-col items-center justify-center"
                            >
                                <div className="text-boxwood/60 text-[12px] mb-0.5 flex items-center gap-1">
                                    <Trophy size={11}/> {t(`ratingCategory.${category}`)}
                                </div>
                                {/* "?" while the rating is provisional (task 46.6), as in the header. */}
                                <div className="text-2xl font-mono font-bold text-amber-400" data-testid={`profile-rating-${category}`}
                                     title={profile.provisional?.includes(category) ? t('nav.provisional') : undefined}>
                                    {profile[key]}{profile.provisional?.includes(category) ? '?' : ''}
                                </div>
                            </div>
                        ))}
                    </div>
                    {/* Three cards in three columns (on a phone: two, the results card below them across both) - they were in a
                        four-column grid with an empty fourth column, and the results label ran out of its card
                        (production 06.12.2026). Labels wrap instead of overflowing. */}
                    <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                        <div
                            className="min-w-0 bg-room-dark border border-amber-900/60 p-5 rounded shadow-inner flex flex-col justify-center">
                            <div
                                className="text-boxwood/60 text-xs mb-1 flex items-center gap-1.5">
                                <Swords size={14} className="shrink-0"/> {t('profile.gamesPlayed')}
                            </div>
                            <div className="text-4xl font-mono font-bold text-blue-400">{totalGames}</div>
                        </div>
                        <div
                            className="min-w-0 bg-room-dark border border-amber-900/60 p-5 rounded shadow-inner flex flex-col justify-center">
                            <div
                                className="text-boxwood/60 text-xs mb-1 flex items-center gap-1.5">
                                <Target size={14} className="shrink-0"/> {t('profile.winRate')}
                            </div>
                            <div className="text-4xl font-mono font-bold text-emerald-400">{winRate}%</div>
                        </div>
                        <div
                            className="col-span-2 sm:col-span-1 min-w-0 bg-room-dark border border-amber-900/60 p-5 rounded shadow-inner flex flex-col justify-center">
                            <div
                                className="text-boxwood/60 text-xs mb-1 flex items-center gap-1.5">
                                <Crosshair size={14} className="shrink-0"/> {t('profile.winDrawLoss')}
                            </div>
                            <div className="text-2xl font-mono font-bold flex gap-2">
                                <span className="text-emerald-400">{wins}</span>
                                <span className="text-boxwood/40">/</span>
                                <span className="text-gray-400">{draws}</span>
                                <span className="text-boxwood/40">/</span>
                                <span className="text-red-400">{losses}</span>
                            </div>
                        </div>
                    </div>
                    {sections(true)}
                </div>
            </div>
            )}

            <div className="bg-acacia-dark border border-amber-900/40 p-5 rounded shadow-heavy">
                <div className="flex flex-wrap items-center justify-between gap-3 mb-6">
                    <h2 className="text-sm text-amber-500/80 font-bold">
                        {t('profile.ratingTrend', {category: t(`ratingCategoryInline.${chartCategory}`)})}
                    </h2>
                    <div className="flex gap-1 p-0.5 bg-black/40 rounded border border-amber-900/40 font-sans">
                        {CHART_CATEGORIES.map((key) => (
                            <button
                                key={key}
                                type="button"
                                aria-pressed={chartCategory === key}
                                onClick={() => setChartCategory(key)}
                                className={`px-3 py-1 rounded text-xs font-bold transition cursor-pointer ${
                                    chartCategory === key
                                        ? 'bg-amber-700 text-white'
                                        : 'text-boxwood/70 hover:text-amber-200'
                                }`}
                            >
                                {t(`ratingCategory.${key}`)}
                            </button>
                        ))}
                    </div>
                </div>
                <div className="h-64 w-full font-sans">
                    {chartData.length > 1 ? (
                        <ResponsiveContainer width="100%" height="100%">
                            <LineChart data={chartData}>
                                <CartesianGrid strokeDasharray="3 3" stroke="#5C3A21" vertical={false}/>
                                <XAxis dataKey="seq" type="number" domain={['dataMin', 'dataMax']} ticks={axis.ticks}
                                       tickFormatter={axis.label} stroke="#8B5A2B"
                                       tick={{fill: '#D0A972', fontSize: 12}} dy={10}/>
                                <YAxis domain={['dataMin - 30', 'dataMax + 30']} stroke="#8B5A2B"
                                       tick={{fill: '#D0A972', fontSize: 12}} dx={-10}/>
                                <Tooltip content={<RatingTooltip/>}/>
                                <Line type="monotone" dataKey="rating" stroke="#fbbf24" strokeWidth={3}
                                      isAnimationActive={false}
                                      dot={<RatingDot r={4} onSelect={openGame} onSelectTournament={openTournament}/>}
                                      activeDot={<RatingDot r={6} active onSelect={openGame}
                                                            onSelectTournament={openTournament}/>}/>
                            </LineChart>
                        </ResponsiveContainer>
                    ) : (
                        <div className="h-full flex items-center justify-center text-boxwood/50">
                            {t('profile.notEnoughGames')}
                        </div>
                    )}
                </div>
            </div>

            <div className="bg-acacia-dark border border-amber-900/40 rounded shadow-heavy overflow-hidden">
                <div className="p-5 border-b border-amber-900/40 bg-black/20">
                    <h2 className="text-sm text-amber-500/80 font-bold">{t('profile.gameHistory')}</h2>
                </div>

                <div className="sm:overflow-x-auto">
                    <table className="block sm:table w-full text-left text-sm font-sans sm:whitespace-nowrap">
                        <thead className="hidden sm:table-header-group bg-black/40 text-boxwood/60 text-xs ">
                        <tr>
                            <th className="px-4 py-4 font-medium">{t('common.white')}</th>
                            <th className="px-4 py-4 font-medium">{t('common.black')}</th>
                            <th className="px-4 py-4 font-medium text-center">{t('common.result')}</th>
                            <th className="px-4 py-4 font-medium text-center">{t('common.opening')}</th>
                            <th className="px-4 py-4 font-medium text-center">{t('common.site')}</th>
                            <th className="px-4 py-4 font-medium text-center">{t('common.date')}</th>
                            <th className="px-4 py-4 font-medium text-right">PGN</th>
                        </tr>
                        </thead>
                        <tbody className="block sm:table-row-group divide-y divide-amber-900/20 text-boxwood-light">
                        {games.length === 0 ? (
                            <tr>
                                <td colSpan={7} className="block sm:table-cell px-6 py-8 text-center text-boxwood/50 font-serif">
                                    {t('profile.noGames')}
                                </td>
                            </tr>
                        ) : (
                            games.map((game) => {
                                const isWhite = game.white_username === profile.username;
                                let resultColor = 'text-gray-400';
                                let resultText = t('common.draw');

                                if (game.result === '1-0' || game.result === '0-1') {
                                    const won = (game.result === '1-0') === isWhite;
                                    resultColor = won ? 'text-emerald-400' : 'text-red-400';
                                    // An arena no-show (task 42.17): the arena's count, said as a win or a loss by no-show.
                                    resultText = game.no_show
                                        ? t(won ? 'profile.noShowWin' : 'profile.noShowLoss')
                                        : t(won ? 'common.win' : 'common.loss');
                                }

                                return (
                                    <tr
                                        key={game.game_id}
                                        data-testid={game.no_show ? 'history-no-show' : undefined}
                                        // A no-show has no moves to view: the row does not open the game viewer.
                                        onClick={game.no_show ? undefined : () => navigate(`/game/${game.game_id}`, {state: {game}})}
                                        className={`grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 px-3 py-2 sm:table-row sm:p-0 ${game.no_show ? 'transition group' : 'hover:bg-black/30 transition group cursor-pointer'}`}
                                        title={t(game.no_show ? 'profile.noShowHint' : 'profile.openGameHint')}
                                    >
                                        <td className="col-start-1 row-start-1 py-0.5 sm:px-4 sm:py-4">
                                            <div className="flex items-center gap-2">
                                                <span
                                                    className="w-3 h-3 shrink-0 rounded-sm border border-gray-400 bg-white inline-block"></span>
                                                <PlayerNameLink
                                                    name={game.white_username}
                                                    onClick={(e) => e.stopPropagation()}
                                                    className={`font-bold hover:underline ${isWhite ? 'text-amber-300' : ''}`}
                                                />
                                                {game.white_rating !== null && <span
                                                    className="text-xs font-mono text-boxwood/50">({game.white_rating})</span>}
                                            </div>
                                        </td>
                                        <td className="col-start-1 row-start-2 py-0.5 sm:px-4 sm:py-4">
                                            <div className="flex items-center gap-2">
                                                <span
                                                    className="w-3 h-3 shrink-0 rounded-sm border border-gray-600 bg-black inline-block"></span>
                                                <PlayerNameLink
                                                    name={game.black_username}
                                                    onClick={(e) => e.stopPropagation()}
                                                    className={`font-bold hover:underline ${!isWhite ? 'text-amber-300' : ''}`}
                                                />
                                                {game.black_rating !== null && <span
                                                    className="text-xs font-mono text-boxwood/50">({game.black_rating})</span>}
                                            </div>
                                        </td>
                                        {/* On a phone the result column is at most 6rem wide: a long result ("win by
                                            no-show") takes two lines instead of squeezing both names into four (visual
                                            pass, step 27). */}
                                        <td className="col-start-2 row-start-1 row-span-2 self-center text-right max-w-24 sm:max-w-none sm:text-center sm:px-4 sm:py-4"
                                            data-testid="history-result">
                                            <div className={`font-bold font-serif ${resultColor}`}>
                                                {resultText} <span
                                                className="block sm:inline text-xs opacity-70 sm:ml-1">({game.result})</span>
                                            </div>
                                            {game.blindfold && (
                                                <div className="text-[11px] text-sky-300/90" data-testid="blindfold-badge">
                                                    {t('blindfold.archiveBadge', {level: game.blindfold, peeks: game.peeks ?? 0})}
                                                </div>
                                            )}
                                            {game.assisted && (
                                                <div className="text-[11px] text-amber-300/80" data-testid="assisted-badge">
                                                    {t('coachMode.archiveBadge')}
                                                </div>
                                            )}
                                        </td>
                                        <td className="hidden sm:table-cell px-4 py-4 text-center font-mono text-amber-500/80">
                                            {game.eco || '—'}
                                        </td>
                                        <td className="hidden sm:table-cell px-4 py-4 text-center text-boxwood/70">
                                            {game.site || '—'}
                                        </td>
                                        <td className="col-start-1 row-start-3 self-center pt-1 text-xs text-boxwood/70 font-mono sm:text-sm sm:text-center sm:px-4 sm:py-4">
                                            {gameDisplayDate(game.pgn_date, game.finished_at, language) ?? '—'}
                                        </td>
                                        <td className="col-start-2 row-start-3 pt-1 text-right sm:px-4 sm:py-4">
                                            {/* A no-show has no move record to download (task 42.17). */}
                                            {!game.no_show && <a
                                                href={`${API_BASE_URL}/api/v1/profile/games/${game.game_id}/pgn`}
                                                download
                                                onClick={(e) => e.stopPropagation()}
                                                className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-black/30 hover:bg-amber-900/60 text-amber-400 rounded transition border border-amber-900/40 text-xs font-bold"
                                                title={t('common.downloadPgn')}
                                                aria-label={t('common.downloadPgn')}
                                            >
                                                <Download size={14}/>
                                            </a>}
                                        </td>
                                    </tr>
                                );
                            })
                        )}
                        </tbody>
                    </table>
                </div>

                {gamesTotal > GAMES_PAGE_SIZE && (
                    // On a phone the page count takes its own line above the two buttons, instead of four lines
                    // squeezed between them (visual pass, step 28).
                    <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 px-3 sm:px-5 py-3 border-t border-amber-900/40 bg-black/20 font-sans text-sm"
                         data-testid="games-pager">
                        <button
                            type="button"
                            disabled={gamesPage === 0}
                            onClick={() => setGamesPage((page) => Math.max(0, page - 1))}
                            className={buttonClasses('secondary', 'md')}
                        >
                            {t('profile.newer')}
                        </button>
                        <span className="text-boxwood/70 font-mono max-sm:order-first max-sm:basis-full max-sm:text-center"
                              data-testid="games-pager-count">
                            {t('profile.page', {page: gamesPage + 1, pages: totalPages, total: gamesTotal})}
                        </span>
                        <button
                            type="button"
                            disabled={gamesPage + 1 >= totalPages}
                            onClick={() => setGamesPage((page) => page + 1)}
                            className={buttonClasses('secondary', 'md')}
                        >
                            {t('profile.older')}
                        </button>
                    </div>
                )}
            </div>
        </div>
    );
}