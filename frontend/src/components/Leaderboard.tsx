// --- FILE: frontend/src/components/Leaderboard.tsx ---
// Leaderboard (/leaderboard): the best players in each time control category: bullet, blitz, rapid, classical.
// Data is GET /api/v1/profile/leaderboard (src/api/profile.py): the top 50 by the category's current rating; bots,
// archive players, deleted accounts and players with the unfair play flag are not in it. Route is App.tsx.
// A wide window shows the list in two tables side by side (places 1-25 and 26-50) with compact rows, so about four
// times as many players are seen without scrolling (owner request 19.12); a narrow one keeps a single column.

import {useState, useEffect} from 'react';
import {PlayerMarks} from './PlayerMarks';
import {PlayerAvatar} from './PlayerAvatar';
import {Link, useNavigate} from 'react-router-dom';
import {Trophy, Medal, Crown, ArrowLeft, Swords} from 'lucide-react';
import {renderUiMessage, useI18n} from '../i18n';
import type {UiMessage} from '../i18n';
import {errorMessage} from '../services/apiErrors';
import {profileApi} from '../services/profile';
import type {LeaderboardEntry, RatingCategory} from '../services/profile';
import {buttonClasses} from './ui/Button';
import {PageHeader} from './ui/Page';
import {NAME_WRAP} from './PlayerNameLink';

/** How many top players the table shows. */
const LEADERBOARD_SIZE = 50;
/** From this many players the list splits into two tables side by side on a wide window; fewer stay one column. */
const SPLIT_FROM = 12;

/** The list as the columns a wide window shows: two halves (the first one longer), or one column when it is short. */
export function leaderboardColumns<T>(players: T[]): T[][] {
    if (players.length < SPLIT_FROM) return [players];
    const half = Math.ceil(players.length / 2);
    return [players.slice(0, half), players.slice(half)];
}


// Order of category tabs in the interface.
const CATEGORY_TABS: RatingCategory[] = ['bullet', 'blitz', 'rapid', 'classical'];

/** Leaderboard page with a category switcher; a row leads to the player's profile. */
export default function Leaderboard() {
    const {t} = useI18n();
    const navigate = useNavigate();
    const [category, setCategory] = useState<RatingCategory>('blitz');
    const [players, setPlayers] = useState<LeaderboardEntry[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<UiMessage | null>(null);

    useEffect(() => {
        const fetchLeaderboard = async () => {
            setLoading(true);
            setError(null);
            try {
                const data = await profileApi.leaderboard(category, LEADERBOARD_SIZE);
                setPlayers(Array.isArray(data) ? data : []);
            } catch (err) {
                setError(errorMessage(err, 'leaderboard.loadFailed'));
            } finally {
                setLoading(false);
            }
        };

        fetchLeaderboard();
    }, [category]);

    const renderRankBadge = (rank: number) => {
        if (rank === 1) {
            return (
                <span
                    className="inline-flex items-center justify-center w-8 h-8 rounded-md bg-amber-500/20 border border-amber-400 text-amber-300 font-bold shadow">
                    <Crown size={18}/>
                </span>
            );
        }
        if (rank === 2) {
            return (
                <span
                    className="inline-flex items-center justify-center w-8 h-8 rounded-md bg-slate-300/15 border border-slate-300/60 text-slate-200 font-bold">
                    <Medal size={17}/>
                </span>
            );
        }
        if (rank === 3) {
            return (
                <span
                    className="inline-flex items-center justify-center w-8 h-8 rounded-md bg-amber-700/25 border border-amber-600/60 text-amber-400 font-bold">
                    <Medal size={17}/>
                </span>
            );
        }
        return (
            <span className="inline-flex items-center justify-center w-8 h-8 font-mono font-bold text-boxwood/60">
                {rank}
            </span>
        );
    };

    return (
        <div className="w-full max-w-5xl xl:max-w-7xl flex flex-col gap-4 font-serif">
            <PageHeader
                icon={<Trophy size={24}/>}
                title={t('leaderboard.title')}
                description={t('leaderboard.subtitle', {category: t(`ratingCategoryInline.${category}`)})}
                actions={(
                    <button onClick={() => navigate('/')} className={buttonClasses('secondary', 'md', 'gap-2')}>
                        <ArrowLeft size={16}/> {t('leaderboard.toBoard')}
                    </button>
                )}
            />

            {error && (
                <div className="bg-red-950/80 border border-red-800 p-5 rounded text-red-200 text-center">
                    {renderUiMessage(error, t)}
                </div>
            )}

            <div className="flex gap-2">
                {CATEGORY_TABS.map((tab) => (
                    <button
                        key={tab}
                        type="button"
                        onClick={() => setCategory(tab)}
                        className={`flex-1 px-3.5 py-2.5 rounded-md border text-sm font-bold transition cursor-pointer ${
                            category === tab
                                ? 'bg-amber-700 text-white border-amber-400'
                                : 'bg-acacia-dark hover:bg-black/45 text-amber-200 border-amber-800/50'
                        }`}
                    >
                        {t(`ratingCategory.${tab}`)}
                    </button>
                ))}
            </div>

            <div
                className="bg-acacia-dark border border-amber-900/40 rounded shadow-heavy overflow-hidden min-h-[420px] relative">
                {loading ? (
                    <div className="py-20 flex flex-col items-center justify-center text-amber-500">
                        <Swords size={38} className="animate-spin mb-3"/>
                        <span className="font-bold">{t('leaderboard.loading')}</span>
                    </div>
                ) : (
                    <div className="grid xl:grid-cols-2 xl:divide-x divide-amber-900/40" data-testid="leaderboard-columns">
                    {leaderboardColumns(players).map((rows, column) => (
                    <div key={column} className="overflow-x-auto min-w-0">
                        <table className="w-full text-left text-sm font-sans whitespace-nowrap">
                            <thead
                                className={`bg-room-dark text-boxwood/60 text-xs border-b border-amber-900/50 ${column > 0 ? 'hidden xl:table-header-group' : ''}`}>
                            <tr>
                                <th className="px-2 sm:px-4 py-2.5 font-medium w-10 sm:w-20">{t('leaderboard.place')}</th>
                                <th className="px-2 sm:px-4 py-2.5 font-medium">{t('leaderboard.player')}</th>
                                <th className="px-2 sm:px-4 py-2.5 font-medium text-right whitespace-normal sm:whitespace-nowrap">{t('leaderboard.elo')}</th>
                            </tr>
                            </thead>
                            <tbody className="divide-y divide-amber-900/20 text-boxwood-light">
                            {rows.length === 0 ? (
                                <tr>
                                    <td colSpan={3}
                                        className="px-6 py-12 text-center text-boxwood/50 font-serif text-base">
                                        {t('leaderboard.empty')}
                                    </td>
                                </tr>
                            ) : (
                                rows.map((player) => (
                                    <tr
                                        key={player.username}
                                        onClick={() => navigate(`/profile/${encodeURIComponent(player.username)}`)}
                                        className="hover:bg-black/30 transition cursor-pointer group"
                                    >
                                        <td className="px-2 sm:px-4 py-1.5">
                                            {renderRankBadge(player.rank)}
                                        </td>
                                        <td className="px-2 sm:px-4 py-1.5">
                                            <div className="flex items-center gap-2 sm:gap-3">
                                                <PlayerAvatar username={player.username} avatar={player.avatar} alt={player.username}
                                                              sponsor={player.sponsor} presence
                                                              className="w-8 h-8 shrink-0 rounded border border-amber-900/50 shadow"/>
                                                {/* The name is the link to the profile (keyboard and screen readers reach it);
                                                    the whole row stays clickable for the mouse. It replaced a separate
                                                    "Open" button in every row (visual pass, step 10). On a phone the
                                                    narrower padding, place column and two-line rating header leave the
                                                    name its width, so it breaks only when it really does not fit (visual
                                                    pass, step 26). */}
                                                <Link to={`/profile/${encodeURIComponent(player.username)}`}
                                                      onClick={(e) => e.stopPropagation()}
                                                      className={`block ${NAME_WRAP} whitespace-normal font-bold text-base text-amber-200 group-hover:text-white hover:underline underline-offset-2 transition rounded focus-visible:outline-2 focus-visible:outline-amber-300`}>
                                                    {player.username}
                                                </Link>
                                                <PlayerMarks sponsor={player.sponsor} podium={player.podium}/>
                                            </div>
                                        </td>
                                        <td className="px-2 sm:px-4 py-1.5 text-right">
                                            <span
                                                className="font-mono font-extrabold text-base text-amber-400 px-2.5 py-1 rounded bg-black/40 border border-amber-800/40">
                                                {player.rating}{player.provisional && (
                                                    <span title={t('nav.provisional')}>?</span>
                                                )}
                                            </span>
                                        </td>
                                    </tr>
                                ))
                            )}
                            </tbody>
                        </table>
                    </div>
                    ))}
                    </div>
                )}
            </div>
        </div>
    );
}