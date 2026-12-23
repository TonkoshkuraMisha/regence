// --- FILE: frontend/src/components/watch/WatchPage.tsx ---
// "Watch" (task 16.3): "Game of the day", games in progress (watch - spectator mode on the main board), masters'
// archive with filters by player, years, opening and result, "fun collections". A wide window gets the whole width: games
// between people in two columns, more bot diagrams in a row (owner request 19.12: lists seen without scrolling).
// Data - services/watch.ts (/api/v1/watch/* and /profile/games/live; open without sign-in). Route /watch (App.tsx);
// the "Watch" button opens the main board with state.spectate = the game id.
// Internal blocks: Live - games in progress between people (loaded once) and against bots (a live diagram of each,
// refreshed every BOT_GAMES_POLL_MS while the tab is open: a bot game runs in its player's browser, so there is no
// socket to watch it by), Archive - a filter form (draft is applied by the button into
// filters) with PAGE_SIZE paging, Collections - collections (empty ones are not shown).
// The people of the live games carry the status dot (PresenceDot, task 44.1).

import {useEffect, useState} from 'react';
import {Link, useNavigate} from 'react-router-dom';
import {Eye, Library, Radio, Star} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {LoadFailed, loadFailure, useRetry} from '../ui/LoadFailed';
import {errorMessage} from '../../services/apiErrors';
import {COLLECTIONS, PAGE_SIZE, watchApi} from '../../services/watch';
import type {ArchiveFilters, ArchiveGame, BotGameItem, CollectionKey} from '../../services/watch';
import type {LiveGameItem} from '../chessboard/types';
import {HISTORICAL_BOTS} from '../../config/champions';
import type {HistoricalBotId} from '../../config/champions';
import {MiniDiagram} from '../social/AttachmentCard';

/** How often the games against bots are refreshed, ms: about one bot reply. */
export const BOT_GAMES_POLL_MS = 3000;
/** Size of a bot game's diagram, px. */
const BOT_GAME_DIAGRAM_PX = 144;
import {quietFailure} from '../../services/failures';
import {everyWhileVisible} from '../../hooks/useTick';
import {buttonClasses} from '../ui/Button';
import {NameWithStatus} from '../PresenceDot';

/** Page tabs: games in progress, masters' archive, collections. */
type Tab = 'live' | 'archive' | 'collections';

/** Archive game row with a link to view it: players, to the right of them the result, ECO, year and extra. */
function GameLine({game, extra}: { game: ArchiveGame; extra?: string }) {
    return (
        <Link to={`/game/${game.id}`} className="flex justify-between gap-3 px-2 py-1.5 rounded hover:bg-black/30 text-sm">
            <span className="min-w-0 wrap-anywhere">{game.white} — {game.black}</span>
            <span className="shrink-0 font-mono text-boxwood/75">
                {[game.result, game.eco, game.year, extra].filter(Boolean).join(' · ')}
            </span>
        </Link>
    );
}

/** A game of a player against a bot: a live diagram, who plays whom and the move number. */
function BotGameCard({game}: { game: BotGameItem }) {
    const {t} = useI18n();
    const bot = game.bot_id === 'custom' ? t('watch.workshopBot')
        : HISTORICAL_BOTS[game.bot_id as HistoricalBotId]?.name ?? game.bot_id;
    const player = <NameWithStatus username={game.username}>{game.username}</NameWithStatus>;
    const [white, black] = game.player_color === 'white' ? [player, bot] : [bot, player];
    return (
        <li className="flex flex-col items-center gap-1 bg-black/30 rounded p-2 text-sm" data-testid="watch-bot-game">
            <MiniDiagram fen={game.fen} size={BOT_GAME_DIAGRAM_PX}/>
            <Link to={`/profile/${encodeURIComponent(game.username)}`} className="wrap-anywhere text-center hover:underline">
                {white} — {black}
            </Link>
            <span className="text-xs text-boxwood/70">{t('watch.moveNumber', {n: game.move_number})}</span>
        </li>
    );
}

/**
 * Games against bots, refreshed while the tab is open and visible (a hidden browser tab skips the refresh); nothing is
 * shown while there are none. A failed load counts as none, so "nobody plays" is not held back by it.
 */
function BotGames({onLoaded}: { onLoaded: (count: number) => void }) {
    const {t} = useI18n();
    const [games, setGames] = useState<BotGameItem[]>([]);
    useEffect(() => {
        let alive = true;
        const load = () => {
            if (document.hidden) return;
            watchApi.botGames()
                .then((list) => { if (alive) { setGames(list); onLoaded(list.length); } })
                .catch((err) => {
                    quietFailure('games against bots')(err);
                    if (alive) onLoaded(0);
                });
        };
        load();
        const stop = everyWhileVisible(load, BOT_GAMES_POLL_MS);   // paused in a hidden tab (task 48.18)
        return () => { alive = false; stop(); };
    }, [onLoaded]);
    if (games.length === 0) return null;
    return (
        <section className="flex flex-col gap-2">
            <h2 className="text-sm font-bold text-amber-200">{t('watch.botGames')}</h2>
            <ul className="grid grid-cols-[repeat(auto-fill,minmax(160px,1fr))] gap-2" data-testid="watch-bot-games">
                {games.map((g) => <BotGameCard key={g.username} game={g}/>)}
            </ul>
        </section>
    );
}

/** Games in progress: between people, then against bots. */
function Live() {
    // null - the games against bots are not loaded yet: "nobody plays" waits for them.
    const [botCount, setBotCount] = useState<number | null>(null);
    return (
        <div className="flex flex-col gap-4">
            <PeopleGames noBots={botCount === 0}/>
            <BotGames onLoaded={setBotCount}/>
        </div>
    );
}

/** Games between people in progress; "nobody plays" only when there are no games against bots either. */
function PeopleGames({noBots}: { noBots: boolean }) {
    const {t} = useI18n();
    const navigate = useNavigate();
    const [games, setGames] = useState<LiveGameItem[] | null>(null);
    // A failed load says so (task 48.12): an empty list would read as "nobody is playing".
    const [error, setError] = useState<UiMessage | null>(null);
    const [attempt, retry] = useRetry();
    useEffect(() => {
        setError(null);
        watchApi.live().then(setGames).catch((err) => setError(loadFailure(err)));
    }, [attempt]);
    if (error) return <LoadFailed error={error} onRetry={retry} testId="watch-live-failed"/>;
    if (games === null) return null;
    if (games.length === 0) {
        return noBots ? <p className="text-sm text-boxwood/70" data-testid="watch-live-empty">{t('watch.noLive')}</p> : null;
    }
    return (
        <ul className="grid gap-1 xl:grid-cols-2" data-testid="watch-live">
            {games.map((g) => (
                <li key={g.game_id} className="flex flex-wrap items-center justify-between gap-2 bg-black/30 rounded px-3 py-2 text-sm">
                    <span>
                        <NameWithStatus username={g.white_username}>{g.white_username}</NameWithStatus>
                        {' '}({g.white_rating}{g.white_provisional ? '?' : ''}) —{' '}
                        <NameWithStatus username={g.black_username}>{g.black_username}</NameWithStatus>
                        {' '}({g.black_rating}{g.black_provisional ? '?' : ''})
                    </span>
                    <span className="flex items-center gap-3">
                        <span className="text-xs text-boxwood/70">{Math.round(g.base_time_ms / 60000)}+{Math.round(g.increment_ms / 1000)} · <Eye size={12} className="inline"/> {g.spectators_count}</span>
                        <button type="button" onClick={() => navigate('/', {state: {spectate: g.game_id}})}
                                className={buttonClasses('primary', 'sm')}>{t('watch.spectate')}</button>
                    </span>
                </li>
            ))}
        </ul>
    );
}

function Archive() {
    const {t} = useI18n();
    const [draft, setDraft] = useState<ArchiveFilters>({});
    const [filters, setFilters] = useState<ArchiveFilters>({});
    const [page, setPage] = useState<{ total: number; items: ArchiveGame[] } | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);

    useEffect(() => {
        setError(null);
        watchApi.archive(filters).then(setPage).catch((err) => setError(errorMessage(err, 'common.networkError')));
    }, [filters]);

    const set = (key: keyof ArchiveFilters, value: string) => setDraft((d) => ({
        ...d, [key]: key === 'year_from' || key === 'year_to' ? (value ? Number(value) : undefined) : (value || undefined),
    }));
    const offset = filters.offset ?? 0;

    return (
        <div className="flex flex-col gap-3">
            <form className="flex flex-wrap gap-2 items-end text-sm" data-testid="watch-filters"
                  onSubmit={(e) => {
                      e.preventDefault();
                      setFilters({...draft, offset: 0});
                  }}>
                <label className="flex flex-col gap-1">{t('watch.player')}
                    <input value={draft.player ?? ''} onChange={(e) => set('player', e.target.value)} maxLength={60}
                           className="field px-2 py-1 w-44" data-testid="filter-player"/>
                </label>
                <label className="flex flex-col gap-1">{t('watch.yearFrom')}
                    <input type="number" value={draft.year_from ?? ''} onChange={(e) => set('year_from', e.target.value)}
                           className="field px-2 py-1 w-24" data-testid="filter-year-from"/>
                </label>
                <label className="flex flex-col gap-1">{t('watch.yearTo')}
                    <input type="number" value={draft.year_to ?? ''} onChange={(e) => set('year_to', e.target.value)}
                           className="field px-2 py-1 w-24"/>
                </label>
                <label className="flex flex-col gap-1">{t('watch.eco')}
                    <input value={draft.eco ?? ''} onChange={(e) => set('eco', e.target.value.trim())} maxLength={3} placeholder="C60"
                           className="field px-2 py-1 w-20" data-testid="filter-eco"/>
                </label>
                <label className="flex flex-col gap-1">{t('watch.result')}
                    <select value={draft.result ?? ''} onChange={(e) => set('result', e.target.value)} className="field px-2 py-1">
                        <option value="">{t('watch.anyResult')}</option>
                        <option value="1-0">1-0</option>
                        <option value="0-1">0-1</option>
                        <option value="1/2-1/2">½-½</option>
                    </select>
                </label>
                <button type="submit" className={buttonClasses('primary', 'md')}>{t('watch.search')}</button>
            </form>
            {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
            {page && (
                <>
                    <p className="text-xs text-boxwood/70" data-testid="watch-total">{t('watch.found', {count: page.total})}</p>
                    <div className="flex flex-col" data-testid="watch-archive">
                        {page.items.map((g) => <GameLine key={g.id} game={g}/>)}
                    </div>
                    <div className="flex gap-2 text-sm">
                        <button type="button" disabled={offset === 0} onClick={() => setFilters((f) => ({...f, offset: Math.max(0, offset - PAGE_SIZE)}))}
                                className="px-2 py-1 rounded bg-black/30 disabled:opacity-40">{t('watch.prev')}</button>
                        <button type="button" disabled={offset + PAGE_SIZE >= page.total} data-testid="watch-next"
                                onClick={() => setFilters((f) => ({...f, offset: offset + PAGE_SIZE}))}
                                className="px-2 py-1 rounded bg-black/30 disabled:opacity-40">{t('watch.next')}</button>
                    </div>
                </>
            )}
        </div>
    );
}

function Collections() {
    const {t} = useI18n();
    const [data, setData] = useState<Record<CollectionKey, (ArchiveGame & { value: number })[]> | null>(null);
    useEffect(() => {
        // An extra section: without it the page still works, so a failure is only logged (task 48.12).
        watchApi.collections().then((r) => setData(r.collections)).catch(quietFailure('watch collections'));
    }, []);
    if (!data) return null;
    return (
        <div className="grid md:grid-cols-2 gap-3" data-testid="watch-collections">
            {COLLECTIONS.filter((key) => data[key]?.length).map((key) => (
                <section key={key} className="bg-black/20 rounded p-2" data-testid={`collection-${key}`}>
                    <h3 className="font-bold text-amber-200 text-sm">{t(`watch.collections.${key}.title`)}</h3>
                    <p className="text-xs text-boxwood/70 mb-1">{t(`watch.collections.${key}.hint`)}</p>
                    {data[key].map((g) => <GameLine key={g.id} game={g} extra={t(`watch.collections.${key}.value`, {n: g.value})}/>)}
                </section>
            ))}
        </div>
    );
}

export function WatchPage() {
    const {t} = useI18n();
    const [tab, setTab] = useState<Tab>('live');
    const [daily, setDaily] = useState<ArchiveGame | null>(null);
    useEffect(() => {
        watchApi.gameOfTheDay().then((r) => setDaily(r.game)).catch(quietFailure('game of the day'));
    }, []);

    return (
        <div className="w-full max-w-4xl xl:max-w-7xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="watch-page">
            <header className="flex items-center gap-2">
                <Eye className="text-amber-400"/>
                <h1 className="text-2xl font-bold text-amber-200">{t('watch.title')}</h1>
            </header>
            {daily && (
                <Link to={`/game/${daily.id}`} data-testid="watch-daily"
                      className="bg-amber-900/30 border border-amber-600 rounded-lg p-3 flex flex-wrap items-center gap-2 hover:bg-amber-900/50">
                    <Star size={16} className="text-amber-400"/>
                    <span className="font-bold text-amber-200">{t('watch.gameOfTheDay')}:</span>
                    <span>{daily.white} — {daily.black}</span>
                    <span className="text-sm text-boxwood/75">{[daily.site, daily.year, daily.result].filter(Boolean).join(', ')}</span>
                </Link>
            )}
            <Link to="/library" data-testid="watch-library"
                  className="bg-acacia-dark border-2 border-amber-800 hover:border-amber-500 rounded-lg p-3 flex flex-col gap-0.5">
                <span className="font-bold text-amber-200 flex items-center gap-1.5"><Library size={16}/> {t('library.title')}</span>
                <span className="text-sm text-boxwood/80">{t('library.intro')}</span>
            </Link>
            <div className="flex gap-1.5" role="tablist">
                {(['live', 'archive', 'collections'] as const).map((key) => (
                    <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
                            data-testid={`watch-tab-${key}`}
                            className={`px-3 py-1.5 rounded text-sm border flex items-center gap-1.5 ${tab === key ? 'bg-amber-800 border-amber-400 text-white' : 'bg-black/30 border-amber-900/50 hover:border-amber-600'}`}>
                        {key === 'live' && <Radio size={13}/>}{t(`watch.tabs.${key}`)}
                    </button>
                ))}
            </div>
            <section className="bg-acacia p-3 rounded-lg border border-acacia-light/70">
                {tab === 'live' && <Live/>}
                {tab === 'archive' && <Archive/>}
                {tab === 'collections' && <Collections/>}
            </section>
        </div>
    );
}
