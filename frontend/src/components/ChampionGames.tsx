// --- FILE: frontend/src/components/ChampionGames.tsx ---
// Champion archive page (/champions/:id): the list of their games from the masters archive (the server loads them on the first
// request, src/db/seed.py) with date, opponent and result, a jump to the game viewer and PGN download.
// Games are GET /api/v1/profile/<id>/games (paged, by ascending date); the "Guess the move" buttons are services/guess.ts.
// Champion information is config/champions.ts. Route is App.tsx.

import {useState, useEffect} from 'react';
import {useParams, Link, useNavigate} from 'react-router-dom';
import {gameDisplayDate} from '../services/gameDates';
import {profileApi} from '../services/profile';
import type {ProfileGame} from '../services/profile';
import {
    Swords, Download, ArrowLeft, Crown,
    ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight
} from 'lucide-react';
import {CHAMPIONS_LIST} from '../config/champions';
import {API_BASE_URL} from '../config/api';
import {errorMessage} from '../services/apiErrors';
import {guessApi} from '../services/guess';
import {renderUiMessage, useI18n} from '../i18n';
import type {UiMessage} from '../i18n';
import {quietFailure} from '../services/failures';

/**
 * Whether the champion plays this side: the surname matches one of the words of the name, case-insensitive
 * ("Tal, Mikhail", "TAL, M."). A substring search will not do: "tal" would also be found in "Vitaly".
 */
export function isChampionName(username: string, championId: string): boolean {
    const surname = championId.toLowerCase();
    return username.toLowerCase().split(/[^\p{L}]+/u).includes(surname);
}

/** Champion archive page: header, a paged list of games and a jump to the viewer. */
export default function ChampionGames() {
    const {t, language} = useI18n();
    const {championId} = useParams<{ championId: string }>();
    const navigate = useNavigate();

    const [games, setGames] = useState<ProfileGame[]>([]);
    const [totalGames, setTotalGames] = useState<number>(0);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<UiMessage | null>(null);
    // Page games with selected "Guess the master's move" moments (14.3): game id -> first position.
    const [guessStarts, setGuessStarts] = useState<Record<string, number>>({});

    const [page, setPage] = useState(1);
    const [limit, setLimit] = useState(25);

    const champion = CHAMPIONS_LIST.find(c => c.id === championId);

    useEffect(() => {
        const fetchGames = async () => {
            setLoading(true);
            setError(null);
            try {
                const offset = (page - 1) * limit;
                const data = await profileApi.games(championId ?? '', limit, offset, 'asc');
                setTotalGames(data.total || 0);
                setGames(data.items || []);
                const ids = (data.items || []).map((g) => g.game_id);
                setGuessStarts({});
                if (ids.length) {
                    guessApi.ofGames(ids).then((r) => setGuessStarts(r?.games ?? {})).catch(quietFailure('guess-the-move starts'));  // the buttons are not the main thing
                }

            } catch (err) {
                setError(errorMessage(err, 'championGames.loadFailed'));
            } finally {
                setLoading(false);
            }
        };

        if (championId) fetchGames();
    }, [championId, page, limit]);

    if (!champion) {
        return (
            <div className="bg-red-950/80 border border-red-800 p-6 rounded text-red-200 text-center font-serif">
                <h2 className="text-xl font-bold mb-2">{t('common.error')}</h2>
                <p>{t('championGames.unknownChampion', {id: championId ?? ''})}</p>
                <Link to="/" className="mt-4 inline-block text-amber-400 hover:underline">{t('common.home')}</Link>
            </div>
        );
    }

    const totalPages = Math.max(1, Math.ceil(totalGames / limit));

    const getVisiblePages = () => {
        const pages = [];
        let start = Math.max(1, page - 2);
        let end = Math.min(totalPages, page + 2);

        if (page <= 3) end = Math.min(5, totalPages);
        if (page >= totalPages - 2) start = Math.max(1, totalPages - 4);

        for (let i = start; i <= end; i++) {
            pages.push(i);
        }
        return pages;
    };

    return (
        <div className="w-full max-w-6xl flex flex-col gap-6 font-serif">

            <div
                className="bg-acacia-dark border border-amber-900/40 p-6 rounded shadow-heavy flex items-center gap-6 relative overflow-hidden">
                <div className="absolute top-0 right-0 p-4 opacity-5 pointer-events-none">
                    <Crown size={180}/>
                </div>

                <img loading="lazy" decoding="async"
                    src={champion.img}
                    alt={champion.name}
                    referrerPolicy="no-referrer"
                    className="w-32 h-32 object-cover rounded-lg bg-black/40 shadow-inner border-2 border-amber-600/40 z-10"
                />

                <div className="flex flex-col z-10">
                    <div
                        className="text-amber-600 text-sm font-bold uppercase tracking-widest mb-1 flex items-center gap-2">
                        <Crown size={16}/> {t('championGames.archive')}
                    </div>
                    <h1 className="text-4xl font-bold text-amber-200 mb-2">{champion.name}</h1>
                    <div className="text-boxwood-light/80">
                        {t('championGames.era')} <span className="font-mono text-amber-400 font-bold ml-1">{champion.years}</span>
                    </div>
                    <div className="text-boxwood-light/80 mt-1">
                        {t('championGames.gamesInDatabase')} <span className="font-mono text-amber-400 font-bold ml-1">{totalGames}</span>
                    </div>
                </div>
            </div>

            {error && (
                <div className="bg-red-950/80 border border-red-800 p-6 rounded text-red-200 text-center shadow-heavy">
                    <h2 className="text-xl font-bold mb-2">{t('common.loadingError')}</h2>
                    <p>{renderUiMessage(error, t)}</p>
                </div>
            )}

            <div className="bg-acacia-dark border border-amber-900/40 rounded shadow-heavy flex flex-col min-h-[500px]">
                <div className="p-5 border-b border-amber-900/40 bg-black/20 flex items-center gap-4">
                    <button
                        onClick={() => window.history.back()}
                        className="p-1.5 bg-black/20 hover:bg-black/40 rounded transition border border-amber-900/50"
                        title={t('common.back')}
                        aria-label={t('common.back')}
                    >
                        <ArrowLeft size={16} className="text-amber-500"/>
                    </button>
                    <h2 className="text-sm uppercase tracking-widest text-amber-500/80 font-bold">
                        {t('championGames.chronology')}
                    </h2>
                </div>

                <div className="flex-1 overflow-x-auto relative">
                    {loading && (
                        <div
                            className="absolute inset-0 z-20 bg-acacia-dark/80 backdrop-blur-sm flex flex-col items-center justify-center text-amber-500">
                            <Swords size={40} className="animate-spin mb-4"/>
                            <span className="font-bold">{t('championGames.loading')}</span>
                        </div>
                    )}

                    <table className="w-full text-left text-sm font-sans whitespace-nowrap">
                        <thead
                            className="bg-[#1A120B] text-boxwood/60 uppercase text-xs tracking-wider sticky top-0 z-10 border-b border-amber-900/50 shadow">
                        <tr>
                            <th className="px-4 py-4 font-medium">{t('board.moveNumber')}</th>
                            <th className="px-4 py-4 font-medium">{t('common.white')}</th>
                            <th className="px-4 py-4 font-medium">{t('common.black')}</th>
                            <th className="px-4 py-4 font-medium text-center">{t('common.result')}</th>
                            <th className="px-4 py-4 font-medium text-center">{t('common.opening')}</th>
                            <th className="px-4 py-4 font-medium text-center">{t('common.site')}</th>
                            <th className="px-4 py-4 font-medium text-center">{t('common.date')}</th>
                            <th className="px-4 py-4 font-medium text-right">PGN</th>
                        </tr>
                        </thead>
                        <tbody className="divide-y divide-amber-900/20 text-boxwood-light">
                        {games.length === 0 && !loading ? (
                            <tr>
                                <td colSpan={8} className="px-6 py-12 text-center text-boxwood/50 font-serif text-lg">
                                    {t('championGames.empty')}
                                </td>
                            </tr>
                        ) : (
                            games.map((game, index) => {
                                const isWhite = isChampionName(game.white_username, champion.id);
                                let resultColor = 'text-gray-400';
                                let resultText = t('common.draw');

                                if (game.result === '1-0') {
                                    resultColor = isWhite ? 'text-emerald-400' : 'text-red-400';
                                    resultText = t(isWhite ? 'common.win' : 'common.loss');
                                } else if (game.result === '0-1') {
                                    resultColor = isWhite ? 'text-red-400' : 'text-emerald-400';
                                    resultText = t(isWhite ? 'common.loss' : 'common.win');
                                }

                                const absoluteIndex = (page - 1) * limit + index + 1;

                                return (
                                    <tr
                                        key={game.game_id}
                                        onClick={() => navigate(`/game/${game.game_id}`, {state: {game}})}
                                        className="hover:bg-black/30 transition group cursor-pointer"
                                    >
                                        <td className="px-4 py-4 font-mono text-boxwood/40">
                                            {absoluteIndex}
                                        </td>
                                        <td className="px-4 py-4">
                                            <div className="flex items-center gap-2">
                                                <span
                                                    className="w-3 h-3 rounded-sm border border-gray-400 bg-white inline-block"></span>
                                                <span className={`font-bold ${isWhite ? 'text-amber-300' : ''}`}>
                            {game.white_username}
                          </span>
                                            </div>
                                        </td>
                                        <td className="px-4 py-4">
                                            <div className="flex items-center gap-2">
                                                <span
                                                    className="w-3 h-3 rounded-sm border border-gray-600 bg-black inline-block"></span>
                                                <span className={`font-bold ${!isWhite ? 'text-amber-300' : ''}`}>
                            {game.black_username}
                          </span>
                                            </div>
                                        </td>
                                        <td className="px-4 py-4 text-center">
                                            <div className={`font-bold font-serif ${resultColor}`}>
                                                {resultText} <span
                                                className="text-xs opacity-70 ml-1">({game.result})</span>
                                            </div>
                                        </td>
                                        <td className="px-4 py-4 text-center font-mono text-amber-500/80">
                                            {game.eco || '—'}
                                        </td>
                                        <td className="px-4 py-4 text-center text-boxwood/70">
                                            {game.site || '—'}
                                        </td>
                                        <td className="px-4 py-4 text-center text-boxwood/70 font-mono">
                                            {gameDisplayDate(game.pgn_date, game.finished_at, language) ?? '—'}
                                        </td>
                                        <td className="px-4 py-4 text-right whitespace-nowrap">
                                            {guessStarts[String(game.game_id)] !== undefined && (
                                                <Link to={`/guess/${guessStarts[String(game.game_id)]}?whole=1`}
                                                      onClick={(e) => e.stopPropagation()}
                                                      data-testid={`champion-guess-${game.game_id}`}
                                                      className="inline-flex items-center gap-1.5 px-3 py-1.5 mr-2 bg-black/30 hover:bg-amber-900/60 text-amber-400 rounded transition border border-amber-900/40 text-xs font-bold"
                                                      title={t('guess.openFromGame')} aria-label={t('guess.openFromGame')}>
                                                    <Crown size={14}/>
                                                </Link>
                                            )}
                                            <a
                                                href={`${API_BASE_URL}/api/v1/profile/games/${game.game_id}/pgn`}
                                                download
                                                onClick={(e) => e.stopPropagation()}
                                                className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-black/30 hover:bg-amber-900/60 text-amber-400 rounded transition border border-amber-900/40 text-xs font-bold"
                                                title={t('common.downloadPgn')}
                                                aria-label={t('common.downloadPgn')}
                                            >
                                                <Download size={14}/>
                                            </a>
                                        </td>
                                    </tr>
                                )
                            })
                        )}
                        </tbody>
                    </table>
                </div>

                {/* Pagination panel */}
                {totalGames > 0 && (
                    <div
                        className="bg-[#1A120B] p-4 border-t border-amber-900/50 flex flex-col sm:flex-row justify-between items-center gap-4">
                        <div className="flex items-center gap-3 text-boxwood/60 text-sm">
                            <span className="hidden sm:inline">{t('championGames.perPage')}</span>
                            <select
                                aria-label={t('championGames.perPageLabel')}
                                value={limit}
                                onChange={(e) => {
                                    setLimit(Number(e.target.value));
                                    setPage(1);
                                }}
                                className="bg-black/40 border border-amber-900/50 rounded px-2 py-1 text-amber-200 outline-none cursor-pointer focus:border-amber-600"
                            >
                                <option value="25">25</option>
                                <option value="50">50</option>
                            </select>
                            <span className="font-mono bg-black/30 px-2 py-1 rounded">{t('championGames.total', {total: totalGames})}</span>
                        </div>

                        <div className="flex items-center gap-1.5">
                            <button
                                onClick={() => setPage(1)}
                                disabled={page === 1}
                                aria-label={t('championGames.firstPage')}
                                title={t('championGames.firstPage')}
                                className="p-1.5 rounded bg-black/40 hover:bg-amber-900/60 disabled:opacity-30 disabled:cursor-not-allowed text-amber-500 transition border border-transparent hover:border-amber-900/50"
                            >
                                <ChevronsLeft size={18}/>
                            </button>
                            <button
                                onClick={() => setPage(p => Math.max(1, p - 1))}
                                disabled={page === 1}
                                aria-label={t('championGames.previousPage')}
                                title={t('championGames.previousPage')}
                                className="p-1.5 rounded bg-black/40 hover:bg-amber-900/60 disabled:opacity-30 disabled:cursor-not-allowed text-amber-500 transition border border-transparent hover:border-amber-900/50"
                            >
                                <ChevronLeft size={18}/>
                            </button>

                            <div className="flex items-center gap-1 mx-2">
                                {getVisiblePages().map(p => (
                                    <button
                                        key={p}
                                        onClick={() => setPage(p)}
                                        aria-current={page === p ? 'page' : undefined}
                                        className={`w-8 h-8 rounded text-sm font-bold font-mono transition flex items-center justify-center ${
                                            page === p
                                                ? 'bg-amber-600 text-white shadow shadow-amber-600/20'
                                                : 'bg-black/40 text-amber-500 hover:bg-amber-900/60 border border-transparent hover:border-amber-900/50'
                                        }`}
                                    >
                                        {p}
                                    </button>
                                ))}
                            </div>

                            <button
                                onClick={() => setPage(p => Math.min(totalPages, p + 1))}
                                disabled={page === totalPages}
                                aria-label={t('championGames.nextPage')}
                                title={t('championGames.nextPage')}
                                className="p-1.5 rounded bg-black/40 hover:bg-amber-900/60 disabled:opacity-30 disabled:cursor-not-allowed text-amber-500 transition border border-transparent hover:border-amber-900/50"
                            >
                                <ChevronRight size={18}/>
                            </button>
                            <button
                                onClick={() => setPage(totalPages)}
                                disabled={page === totalPages}
                                aria-label={t('championGames.lastPage')}
                                title={t('championGames.lastPage')}
                                className="p-1.5 rounded bg-black/40 hover:bg-amber-900/60 disabled:opacity-30 disabled:cursor-not-allowed text-amber-500 transition border border-transparent hover:border-amber-900/50"
                            >
                                <ChevronsRight size={18}/>
                            </button>
                        </div>
                    </div>
                )}
            </div>
        </div>
    );
}