// --- FILE: frontend/src/components/tournaments/TournamentsPage.tsx ---
// Tournaments (task 15.3): /tournaments - own tournaments and creating a new one; /tournaments/:id - a tournament: table or bracket,
// games by round (beside the table on a wide window, owner request 19.12), "Play my game", prize-winner diploma. Games between bots are played by the server - the page
// refreshes the state while they are in progress.
// List layout (owner plan 18.11, shared components): header, "Arenas" and "Time Machine" cards - and "Tournaments by
// players" with the way to organise one while the server has them on (CUSTOM_EVENTS_ENABLED, owner 13.12: the option must
// be where tournaments are) - "My tournaments" with a place or status label, career and tournament creation.
// Data: services/tournaments.ts (listTournaments, createTournament, getTournament, playMyGame, withdrawTournament),
// bot catalogue services/botCatalog.ts and player personalities services/personalities.ts; player name - GET /api/v1/profile/me.
// Routes - App.tsx. Any player picks opponents for their own tournament - no strength thresholds.

import {useCallback, useEffect, useMemo, useState} from 'react';
import {Link, useNavigate, useParams} from 'react-router-dom';
import {CalendarDays, Hourglass, Swords, Trophy} from 'lucide-react';
import {Badge, ButtonLink, Card, CardGrid, EmptyState, Page, PageHeader, Section} from '../ui';
import {useLoadedSiteConfig} from '../../services/beta';
import {renderUiMessage, useI18n} from '../../i18n';
import type {MessageKey, UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {HISTORICAL_BOTS_LIST} from '../../config/champions';
import {ALL_TIME_CONTROLS} from '../../config/timeControls';
import {fetchBotCatalog, strengthLabel} from '../../services/botCatalog';
import type {BotStrength, CatalogArchetype} from '../../services/botCatalog';
import {listPersonalities} from '../../services/personalities';
import type {Personality} from '../../services/personalities';
import {
    botGamesRunning, createTournament, gameStart, getFormatSizes, getTournament, listTournaments, myLastGame, myPendingGame, opponentPage,
    participantName,
    playMyGame, totalRounds as roundsTotal, withdrawTournament,
} from '../../services/tournaments';
import {tournamentGameHeldHere} from '../../services/pendingBotSave';
import {eventTitle} from '../../services/timeMachine';
import {LegendsAnnouncement} from './LegendsWeek';
import {RealResult} from './TimeMachine';
import type {
    ParticipantKind, RandomOpponents, Tournament, TournamentFormat, TournamentGame, TournamentSummary,
} from '../../services/tournaments';
import {ladderOpponentName} from '../../config/players';
import {Diploma} from './Diploma';
import {tournamentRows, tournamentStats, tournamentSummary} from '../../services/tournamentResults';
import {TournamentCelebration} from './TournamentCelebration';
import {markCelebrated, shouldCelebrate} from './celebrationMarks';
import {tournamentTitle} from './TournamentGameBar';
import {Career} from './Career';
import {GuestNotice} from '../GuestNotice';
import {getToken} from '../../services/authToken';
import {accountApi} from '../../services/account';
import {quietFailure, showFailure} from '../../services/failures';
import {confirmAction} from '../../services/confirm';
import {LoadFailed} from '../ui/LoadFailed';
import {buttonClasses} from '../ui/Button';

// Tournament page refresh period (ms) while the server plays bot games.
const POLL_MS = 3000;

// Selected opponent: participant kind (bot, archetype, player personality) and its id; pickKey - the key for comparison.
type Pick = { kind: ParticipantKind; id: string | number };
const pickKey = (p: Pick) => `${p.kind}:${p.id}`;

/** New tournament form: format, size, control and opponents - picked manually or random (modes my_level/stronger/weaker). */
function CreateTournament() {
    const {t, tp} = useI18n();
    const navigate = useNavigate();
    const [format, setFormat] = useState<TournamentFormat>('round_robin');
    const [size, setSize] = useState(4);
    // Allowed sizes per format - from the server (GET /tournaments/formats); before the response the list has only the current size.
    const [formatSizes, setFormatSizes] = useState<Record<TournamentFormat, number[]> | null>(null);
    const [picks, setPicks] = useState<Pick[]>([]);
    // Opponents: picked manually or random from a strength range (task 15.4).
    const [mode, setMode] = useState<'chosen' | RandomOpponents>('chosen');
    const presets = useMemo(() => ALL_TIME_CONTROLS.filter((o) => !o.isManual), []);
    const [timeControlId, setTimeControlId] = useState(presets.find((o) => o.base === 5)?.id ?? presets[0].id);
    const [archetypes, setArchetypes] = useState<CatalogArchetype[]>([]);
    // Strength of historic bots from the server catalogue: tournament seeding goes by measured strength, and that is what we show.
    const [historical, setHistorical] = useState<Record<string, BotStrength>>({});
    const [personalities, setPersonalities] = useState<Personality[]>([]);
    const [error, setError] = useState<UiMessage | null>(null);
    const [busy, setBusy] = useState(false);

    useEffect(() => {
        getFormatSizes().then(setFormatSizes).catch(quietFailure('format sizes'));
        fetchBotCatalog().then((c) => {
            setArchetypes(c.archetypes);
            setHistorical(Object.fromEntries(c.historical.map((h) => [h.id, h])));
        }).catch(quietFailure('bot catalog'));
        const token = getToken();
        if (token) listPersonalities(token).then(setPersonalities).catch(quietFailure('own personalities'));
    }, []);

    const needed = size - 1;
    const toggle = (pick: Pick) => setPicks((current) => current.some((p) => pickKey(p) === pickKey(pick))
        ? current.filter((p) => pickKey(p) !== pickKey(pick))
        : current.length < needed ? [...current, pick] : current);
    const chosen = (pick: Pick) => picks.some((p) => pickKey(p) === pickKey(pick));

    const submit = async () => {
        const control = presets.find((o) => o.id === timeControlId)!;
        setBusy(true);
        setError(null);
        try {
            const created = await createTournament({
                format, size, participants: mode === 'chosen' ? picks : [], ...(mode === 'chosen' ? {} : {random: mode}),
                base_time_ms: control.base * 60000, increment_ms: control.inc * 1000,
            });
            navigate(`/tournaments/${created.id}`);
        } catch (err) {
            setError(errorMessage(err, 'tournaments.createFailed'));
        } finally {
            setBusy(false);
        }
    };

    const chip = (pick: Pick, label: string, rating?: string) => (
        <button key={pickKey(pick)} type="button" onClick={() => toggle(pick)} aria-pressed={chosen(pick)}
                className={`px-2 py-1 rounded border text-sm cursor-pointer ${chosen(pick)
                    ? 'bg-amber-800 border-amber-400 text-white' : 'bg-black/30 border-amber-900/50 hover:border-amber-600'}`}>
            {label}{rating ? <span className="ml-1 font-mono text-amber-300/80">{rating}</span> : null}
        </button>
    );

    return (
        <section className="bg-acacia p-4 rounded-lg border border-acacia-light/70 flex flex-col gap-3" data-testid="create-tournament">
            <h2 className="text-lg font-bold text-amber-200">{t('tournaments.newTournament')}</h2>
            <div className="flex flex-wrap gap-4">
                <label className="flex flex-col text-sm gap-1">
                    {t('tournaments.format')}
                    <select value={format} className="field px-2 py-1"
                            onChange={(e) => {
                                const next = e.target.value as TournamentFormat;
                                setFormat(next);
                                const allowed = formatSizes?.[next];
                                if (allowed?.length && !allowed.includes(size)) setSize(allowed[0]);
                                setPicks([]);
                            }}>
                        {(['round_robin', 'knockout', 'swiss'] as const).map((f) => <option key={f} value={f}>{t(`tournaments.formats.${f}`)}</option>)}
                    </select>
                </label>
                <label className="flex flex-col text-sm gap-1">
                    {t('tournaments.size')}
                    <select value={size} className="field px-2 py-1"
                            onChange={(e) => {
                                setSize(Number(e.target.value));
                                setPicks([]);
                            }}>
                        {(formatSizes?.[format] ?? [size]).map((n) => <option key={n} value={n}>{n}</option>)}
                    </select>
                </label>
                <label className="flex flex-col text-sm gap-1">
                    {t('tournaments.timeControl')}
                    <select value={timeControlId} className="field px-2 py-1"
                            onChange={(e) => setTimeControlId(e.target.value as typeof timeControlId)}>
                        {presets.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
                    </select>
                </label>
            </div>
            <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label={t('career.opponents')}>
                {(['chosen', 'my_level', 'stronger', 'weaker'] as const).map((m) => (
                    <button key={m} type="button" role="radio" aria-checked={mode === m} onClick={() => setMode(m)}
                            data-testid={`opponents-mode-${m}`}
                            className={`px-2 py-1 rounded border text-sm ${mode === m ? 'bg-amber-800 border-amber-400 text-white' : 'bg-black/30 border-amber-900/50 hover:border-amber-600'}`}>
                        {t(`career.modes.${m}`)}
                    </button>
                ))}
            </div>
            {mode !== 'chosen' && <p className="text-sm text-amber-300" data-testid="opponents-random">{t('career.randomHint', {count: needed})}</p>}
            {mode === 'chosen' && <p className="text-sm text-amber-300" data-testid="opponents-needed">
                {tp('tournaments.chooseOpponents', needed)} ({picks.length}/{needed})
            </p>}
            {mode === 'chosen' && <div className="flex flex-col gap-2">
                <h3 className="text-sm font-bold">{t('tournaments.historicalBots')}</h3>
                <div className="flex flex-wrap gap-1.5">
                    {HISTORICAL_BOTS_LIST.map((b) => chip({kind: 'bot', id: b.id}, ladderOpponentName('historical', b.id, t),
                        historical[b.id] ? strengthLabel(historical[b.id]) : String(b.rating)))}
                </div>
                {archetypes.length > 0 && <h3 className="text-sm font-bold">{t('tournaments.archetypes')}</h3>}
                <div className="flex flex-wrap gap-1.5">
                    {archetypes.map((a) => chip({kind: 'archetype', id: a.id}, ladderOpponentName('archetype', a.id, t), strengthLabel(a)))}
                </div>
                {personalities.length > 0 && <h3 className="text-sm font-bold">{t('tournaments.myOpponents')}</h3>}
                <div className="flex flex-wrap gap-1.5">
                    {personalities.map((p) => chip({kind: 'personality', id: p.id}, p.name, String(p.config.target_elo)))}
                </div>
            </div>}
            {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
            <button type="button" onClick={submit} disabled={busy || (mode === 'chosen' && picks.length !== needed)}
                    className={buttonClasses('primary', 'lg', 'self-start')}>
                {t('tournaments.create')}
            </button>
        </section>
    );
}

/** List page: links to arenas and "Time Machine", my tournaments, career and creation. */
export function TournamentsPage() {
    const {t} = useI18n();
    const {customEvents} = useLoadedSiteConfig();
    const [items, setItems] = useState<TournamentSummary[]>([]);
    const signedIn = Boolean(getToken());
    // A signed-out visitor has no tournaments of their own: asking would only bring back a refusal shown as an error.
    useEffect(() => {
        if (!signedIn) return;
        listTournaments().then(setItems).catch(showFailure('common.networkError'));
    }, [signedIn]);
    return (
        <Page testId="tournaments-page">
            <PageHeader title={t('tournaments.title')} icon={<Trophy size={24}/>} description={t('tournaments.intro')}/>
            <CardGrid cols={customEvents ? 3 : 2}>
                <Card to="/arenas" testId="arenas-link" icon={<Swords size={20}/>}
                      title={t('arenas.title')} description={t('arenas.cta')}/>
                <Card to="/time-machine" testId="time-machine-link" icon={<Hourglass size={20}/>}
                      title={t('timeMachine.title')} description={t('timeMachine.teaser')}/>
                {customEvents && (
                    <Card testId="events-card" icon={<CalendarDays size={20}/>} title={t('events.title')}
                          description={t('events.intro')}
                          footer={<>
                              <ButtonLink to="/events/new" variant="primary" size="sm" data-testid="events-new-link">
                                  {t('events.new')}
                              </ButtonLink>
                              <ButtonLink to="/events" size="sm" data-testid="events-link">{t('tournaments.eventsBrowse')}</ButtonLink>
                          </>}/>
                )}
            </CardGrid>
            {/* A visitor has no tournaments, career or saved results of their own: one note with sign-in instead of an empty
                "my tournaments", the career and a creation form the server would refuse (visual pass, step 9). */}
            {!signedIn && <GuestNotice text="tournaments.guest"/>}
            {signedIn && <Section title={t('tournaments.myTournaments')} testId="my-tournaments">
                {items.length === 0 ? (
                    <EmptyState icon={<Trophy size={28}/>} title={t('tournaments.none')}/>
                ) : (
                    <ul className="flex flex-col gap-1.5">
                        {items.map((item) => (
                            <li key={item.id}>
                                <Link to={`/tournaments/${item.id}`}
                                      className="flex items-center justify-between gap-2 bg-acacia rounded-lg border border-amber-900/50 px-4 py-2.5 hover:border-amber-500 transition-colors">
                                    <span className="font-bold text-amber-100">{t(`tournaments.formats.${item.format}`)} · {item.size}</span>
                                    <Badge tone={item.status === 'finished' ? (item.my_place === 1 ? 'success' : 'neutral') : 'accent'}>
                                        {item.status === 'finished' && item.my_place
                                            ? t('tournaments.placeOf', {place: item.my_place, size: item.size})
                                            : t(`tournaments.statuses.${item.status}`)}
                                    </Badge>
                                </Link>
                            </li>
                        ))}
                    </ul>
                )}
            </Section>}
            <LegendsAnnouncement/>
            {signedIn && <Career/>}
            {signedIn && <CreateTournament/>}
        </Page>
    );
}

/** Game result from the seat's point of view: "1", "½", "0"; empty until the game is played. */
function resultFor(game: TournamentGame, seat: number): string {
    if (!game.result) return '';
    if (game.result === '1/2-1/2') return '½';
    const whiteWon = game.result === '1-0';
    return (game.white_seat === seat) === whiteWon ? '1' : '0';
}

/** Bracket round name by the number of rounds from the end: final, semifinal, quarterfinal or "round N". */
function knockoutRoundName(t: ReturnType<typeof useI18n>['t'], size: number, round: number): string {
    const fromEnd = Math.max(1, Math.ceil(Math.log2(size))) - round;
    if (fromEnd > 2) return t('tournaments.knockoutRounds.round', {n: round});
    return t(`tournaments.knockoutRounds.${fromEnd === 0 ? 'final' : fromEnd === 1 ? 'semifinal' : 'quarterfinal'}`);
}

/**
 * Under a table: how equal points are decided, in the server's order (task 46.6). A code the catalog does not know is left
 * out rather than shown raw.
 */
function TiebreakNote({codes}: {codes?: string[]}) {
    const {t} = useI18n();
    // Own keys only: `in` also sees the prototype's ("constructor"), which would reach t() as undefined (task 39.94).
    const known = (codes ?? []).filter((code) => Object.hasOwn(TIEBREAK_NAMES, code));
    if (!known.length) return null;
    return (
        <p className="mt-2 text-xs text-boxwood/80" data-testid="tournament-tiebreaks">
            {t('tournaments.tiebreakNote', {list: known.map((code) => t(TIEBREAK_NAMES[code])).join(', ')})}
        </p>
    );
}

const TIEBREAK_NAMES: Record<string, MessageKey> = {
    direct_encounter: 'tournaments.tiebreaks.direct_encounter', sonneborn_berger: 'tournaments.tiebreaks.sonneborn_berger',
    buchholz: 'tournaments.tiebreaks.buchholz', seed: 'tournaments.tiebreaks.seed',
};

/** Single tournament page: table (round robin, Swiss) or bracket, round schedule, player actions, diploma and celebration. */
export function TournamentView() {
    const {t, date} = useI18n();
    const navigate = useNavigate();
    const id = Number(useParams().tournamentId);
    const [tournament, setTournament] = useState<Tournament | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const [myName, setMyName] = useState('');
    const [notice, setNotice] = useState<UiMessage | null>(null);
    const [reloadKey, setReloadKey] = useState(0);
    // Results screen (17.11, table - 21.11): on the first look at a finished tournament where the player has a place; repeat - by a button.
    const [celebrating, setCelebrating] = useState(false);
    const finishedPlace = tournament?.status === 'finished'
        ? tournament.players.find((p) => p.seat === tournament.my_seat)?.place ?? null : null;
    useEffect(() => {
        if (tournament && finishedPlace !== null && shouldCelebrate(tournament.id)) setCelebrating(true);
    }, [tournament, finishedPlace]);
    const closeCelebration = useCallback(() => {
        markCelebrated(id);
        setCelebrating(false);
    }, [id]);

    useEffect(() => {
        let alive = true;
        let timer: ReturnType<typeof setTimeout> | null = null;
        const load = () => getTournament(id)
            .then((data) => {
                if (!alive) return;
                setTournament(data);
                // While the server plays bot games - refresh the state.
                if (botGamesRunning(data)) timer = setTimeout(load, POLL_MS);
            })
            .catch((err) => alive && setError(errorMessage(err, 'tournaments.loadFailed')));
        load();
        return () => {
            alive = false;
            if (timer) clearTimeout(timer);
        };
    }, [id, reloadKey]);

    useEffect(() => {
        const token = getToken();
        if (!token) return;
        accountApi.me().then((me) => me.username && setMyName(me.username)).catch(quietFailure('own profile'));
    }, []);

    // A failed load can be tried again (task 45.19, E-5): it used to be the end of the page.
    if (error) {
        return (
            <div className="p-6 flex justify-center">
                <LoadFailed error={error} testId="tournament-failed" onRetry={() => {
                    setError(null);
                    setReloadKey((k) => k + 1);
                }}/>
            </div>
        );
    }
    if (!tournament) return null;

    const name = (seat: number) => participantName(tournament.players.find((p) => p.seat === seat)!, t);
    const rounds = Array.from(new Set(tournament.games.map((g) => g.round))).sort((a, b) => a - b);
    const totalRounds = roundsTotal(tournament);
    const historic = Boolean(tournament.event_key);
    // Knockout bracket: whoever did not play in the first round advanced without playing (by seeding order).
    const firstRoundSeats = new Set(tournament.games.filter((g) => g.round === 1).flatMap((g) => [g.white_seat, g.black_seat]));
    const byes = tournament.format === 'knockout'
        ? tournament.players.filter((p) => !firstRoundSeats.has(p.seat)).sort((a, b) => a.seat - b.seat) : [];
    // In a big tournament the schedule is long: rounds are collapsed, the current one is open.
    const foldRounds = rounds.length > 8;
    const pending = myPendingGame(tournament);
    const me = tournament.players.find((p) => p.seat === tournament.my_seat);
    const winner = tournament.players.find((p) => p.place === 1);
    const lastMine = myLastGame(tournament);

    const play = async () => {
        if (!pending) return;
        try {
            // The server starts the game (task A.2): an abandoned game restarted with the player's consent is a loss, and one
            // this browser holds is resumed (task 41.41).
            const outcome = await playMyGame(tournament.id, pending.id, tournamentGameHeldHere,
                () => confirmAction(t('tournaments.abandonedConfirm')));
            if (outcome === 'cancelled') return;
            if (outcome === 'resume') {
                navigate('/');
                return;
            }
            if (outcome === 'forfeited') {
                setNotice({key: 'tournaments.forfeitedAbandoned'});
                setReloadKey((k) => k + 1);
                return;
            }
        } catch (err) {
            setNotice(errorMessage(err, 'tournaments.loadFailed'));
            return;
        }
        const opponentSeat = pending.white_seat === tournament.my_seat ? pending.black_seat : pending.white_seat;
        navigate('/', {state: {tournamentGame: gameStart(tournament, pending, name(opponentSeat))}});
    };

    const withdraw = async () => {
        if (!(await confirmAction(t('tournaments.withdrawConfirm')))) return;
        try {
            setTournament(await withdrawTournament(tournament.id));
            setNotice({key: 'tournaments.withdrawn'});
            setReloadKey((k) => k + 1);
        } catch (err) {
            setNotice(errorMessage(err, 'tournaments.loadFailed'));
        }
    };

    return (
        <div className="w-full max-w-5xl xl:max-w-7xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="tournament-view">
            <nav className="text-sm">
                {historic
                    ? <Link to="/time-machine" className="underline text-amber-300">{t('timeMachine.title')}</Link>
                    : <Link to="/tournaments" className="underline text-amber-300">{t('tournaments.title')}</Link>}
            </nav>
            <header className="flex flex-wrap items-baseline justify-between gap-2">
                <h1 className="text-2xl font-bold text-amber-200" data-testid="tournament-title">
                    {historic && tournament.event_key ? `${eventTitle(tournament.event_key, t)} · ` : ''}
                    {t(`tournaments.formats.${tournament.format}`)} · {tournament.size}
                </h1>
                <span className="text-sm text-amber-300" data-testid="tournament-status">
                    {tournament.status === 'finished'
                        ? t('tournaments.statuses.finished')
                        : t('tournaments.roundOf', {round: tournament.current_round, total: totalRounds})}
                </span>
            </header>

            {notice && <p role="status" className="text-sm text-amber-200" data-testid="tournament-notice">{renderUiMessage(notice, t)}</p>}
            {tournament.status === 'active' && (
                <div className="bg-acacia p-3 rounded-lg border border-acacia-light/70 flex flex-wrap items-center gap-3">
                    {pending ? (
                        <>
                            <span>{t('tournaments.waitingForYou')}</span>
                            <button type="button" onClick={play}
                                    className={buttonClasses('primary', 'lg')}>
                                {t('tournaments.playMyGame')}
                            </button>
                            {/* Said before the game, not only after it (task 46.6): help during a tournament game is a
                                loss (src/api/bots.py, tournament_forfeit). */}
                            <p className="basis-full order-last text-xs text-boxwood/80" data-testid="tournament-fair-rule">
                                {t('tournaments.fairRule')}
                            </p>
                        </>
                    ) : botGamesRunning(tournament) && <span className="animate-pulse">{t('tournaments.botsPlaying')}</span>}
                    {!tournament.withdrawn && (
                        <button type="button" onClick={withdraw}
                                className="ml-auto px-3 py-1.5 rounded-md bg-black/40 border border-rose-700/60 text-rose-200 hover:bg-black/60 cursor-pointer">
                            {t('tournaments.withdraw')}
                        </button>
                    )}
                </div>
            )}
            {lastMine && (() => {
                const opponentSeat = lastMine.white_seat === tournament.my_seat ? lastMine.black_seat : lastMine.white_seat;
                const page = opponentPage(tournament.players.find((p) => p.seat === opponentSeat)!);
                return (
                    <div className="bg-acacia p-3 rounded-lg border border-acacia-light/70 flex flex-wrap items-center gap-3 text-sm"
                         data-testid="my-last-game">
                        <span>{t('tournaments.myLastGame', {
                            round: lastMine.round, opponent: name(opponentSeat), result: resultFor(lastMine, tournament.my_seat!),
                        })}</span>
                        {lastMine.game_id && (
                            <Link to={`/game/${lastMine.game_id}`} className="underline text-amber-300" data-testid="my-last-game-review">
                                {t('tournaments.viewGame')}
                            </Link>
                        )}
                        {page && (
                            <Link to={page} className="underline text-amber-300" data-testid="my-last-game-opponent">
                                {t('tournaments.opponentCard')}
                            </Link>
                        )}
                    </div>
                );
            })()}
            {tournament.status === 'finished' && winner && (
                <p className="text-lg text-amber-200" data-testid="tournament-winner">{t('tournaments.winner', {name: name(winner.seat)})}</p>
            )}

            {/* A wide window puts the table (or the bracket) and the games side by side, so both are seen without
                scrolling the page (owner request 19.12); a narrow one keeps them one under the other. */}
            <div className="flex flex-col gap-4 xl:grid xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] xl:items-start"
                 data-testid="tournament-body">
            {tournament.format === 'round_robin' ? (
                <section className="bg-acacia p-3 rounded-lg border border-acacia-light/70 overflow-x-auto">
                    <h2 className="font-bold text-amber-200 mb-2">{t('tournaments.crosstable')}</h2>
                    <table className="data-table w-full text-sm" data-testid="crosstable">
                        <thead>
                            <tr className="text-boxwood/70">
                                <th className="text-left px-1">#</th>
                                <th className="text-left px-1">{t('tournaments.player')}</th>
                                {tournament.standings.map((s) => <th key={s.seat} className="px-1">{s.place}</th>)}
                                <th className="px-1">{t('tournaments.points')}</th>
                                <th className="px-1">{t('tournaments.sonnebornBerger')}</th>
                            </tr>
                        </thead>
                        <tbody>
                            {tournament.standings.map((row) => (
                                <tr key={row.seat} className={row.seat === tournament.my_seat ? 'bg-amber-900/30' : ''}>
                                    <td className="px-1">{row.place}</td>
                                    <td className="px-1 whitespace-nowrap">{name(row.seat)}</td>
                                    {tournament.standings.map((col) => {
                                        if (col.seat === row.seat) return <td key={col.seat} className="px-1 bg-black/40"/>;
                                        // In a multi-round tournament a pair meets several times: all results in a row.
                                        const games = tournament.games.filter((g) => g.result
                                            && ((g.white_seat === row.seat && g.black_seat === col.seat)
                                                || (g.white_seat === col.seat && g.black_seat === row.seat)));
                                        return (
                                            <td key={col.seat} className="px-1 text-center font-mono whitespace-nowrap">
                                                {games.map((g) => resultFor(g, row.seat)).join(' ')}
                                            </td>
                                        );
                                    })}
                                    <td className="px-1 text-center font-bold">{row.points}</td>
                                    <td className="px-1 text-center font-mono text-boxwood/80">{row.sonneborn_berger}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                    <TiebreakNote codes={tournament.tiebreaks}/>
                </section>
            ) : tournament.format === 'swiss' ? (
                <section className="bg-acacia p-3 rounded-lg border border-acacia-light/70 overflow-x-auto">
                    <h2 className="font-bold text-amber-200 mb-2">{t('tournaments.crosstable')}</h2>
                    <table className="data-table w-full text-sm" data-testid="swiss-table">
                        <thead>
                            <tr className="text-boxwood/70">
                                <th className="text-left px-1">#</th>
                                <th className="text-left px-1">{t('tournaments.player')}</th>
                                <th className="px-1">{t('tournaments.points')}</th>
                                <th className="px-1">{t('tournaments.buchholz')}</th>
                                <th className="px-1">{t('tournaments.sonnebornBerger')}</th>
                            </tr>
                        </thead>
                        <tbody>
                            {tournament.standings.map((row) => (
                                <tr key={row.seat} className={row.seat === tournament.my_seat ? 'bg-amber-900/30' : ''}>
                                    <td className="px-1">{row.place}</td>
                                    <td className="px-1 whitespace-nowrap">{name(row.seat)}</td>
                                    <td className="px-1 text-center font-bold">{row.points}</td>
                                    <td className="px-1 text-center font-mono text-boxwood/80">{row.buchholz ?? 0}</td>
                                    <td className="px-1 text-center font-mono text-boxwood/80">{row.sonneborn_berger}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                    <TiebreakNote codes={tournament.tiebreaks}/>
                </section>
            ) : (
                <section className="bg-acacia p-3 rounded-lg border border-acacia-light/70 overflow-x-auto" data-testid="bracket">
                    <h2 className="font-bold text-amber-200 mb-2">{t('tournaments.bracket')}</h2>
                    <div className="flex gap-4">
                        {rounds.map((round) => {
                            const boards = Array.from(new Set(tournament.games.filter((g) => g.round === round).map((g) => g.board)));
                            return (
                                <div key={round} className="flex flex-col gap-3 justify-around min-w-[180px]">
                                    <h3 className="text-xs text-boxwood/70">{knockoutRoundName(t, tournament.size, round)}</h3>
                                    {round === 1 && byes.length > 0 && (
                                        // Big bracket: the strongest by seeding pass the first round without playing.
                                        <p className="text-xs text-boxwood/70" data-testid="bracket-byes">
                                            {t('tournaments.byes', {names: byes.map((p) => name(p.seat)).join(', ')})}
                                        </p>
                                    )}
                                    {boards.map((board) => {
                                        const match = tournament.games.filter((g) => g.round === round && g.board === board);
                                        const main = match.find((g) => g.stage === 'main')!;
                                        return (
                                            <div key={board} className="bg-black/30 rounded p-2 text-sm">
                                                {[main.white_seat, main.black_seat].map((seat) => {
                                                    const out = tournament.players.find((p) => p.seat === seat)?.eliminated_round === round;
                                                    return <div key={seat} className={out ? 'text-boxwood/50 line-through' : 'font-bold'}>{name(seat)}</div>;
                                                })}
                                                <div className="text-xs text-boxwood/70 font-mono">{match.map((g) => g.result ?? '…').join(' · ')}</div>
                                            </div>
                                        );
                                    })}
                                </div>
                            );
                        })}
                    </div>
                </section>
            )}

            <section className="bg-acacia p-3 rounded-lg border border-acacia-light/70">
                <h2 className="font-bold text-amber-200 mb-2">{t('tournaments.schedule')}</h2>
                {rounds.map((round) => (
                    <details key={round} className="mb-2" data-testid={`round-${round}`}
                             open={!foldRounds || round === tournament.current_round}>
                        <summary className={`text-xs text-boxwood/70 ${foldRounds ? 'cursor-pointer' : 'list-none'}`}>
                            {tournament.format !== 'knockout'
                                ? t('tournaments.roundOf', {round, total: totalRounds})
                                : knockoutRoundName(t, tournament.size, round)}
                        </summary>
                        <ul className="text-sm">
                            {tournament.games.filter((g) => g.round === round).map((g) => (
                                <li key={g.id} className="flex flex-wrap gap-2 items-baseline" data-testid={`tgame-${g.id}`}>
                                    {g.stage !== 'main' && <span className="text-xs text-amber-300">{t(`tournaments.stages.${g.stage}`)}</span>}
                                    <span>{name(g.white_seat)} — {name(g.black_seat)}</span>
                                    <span className="font-mono">{g.result ?? '…'}</span>
                                    {g.game_id && <Link to={`/game/${g.game_id}`} className="underline text-amber-300">{t('tournaments.viewGame')}</Link>}
                                </li>
                            ))}
                        </ul>
                    </details>
                ))}
            </section>
            </div>

            {historic && tournament.event_key && (
                <RealResult eventKey={tournament.event_key} finished={tournament.status === 'finished'} myPlace={me?.place ?? null}/>
            )}

            {tournament.status === 'finished' && me?.place != null && me.place <= 3 && (
                <Diploma name={myName || t('tournaments.you')} place={me.place}
                         format={historic && tournament.event_key ? eventTitle(tournament.event_key, t)
                             : t(`tournaments.formats.${tournament.format}`)} size={tournament.size}
                         date={date(tournament.finished_at ?? tournament.created_at, 'numericDate')}/>
            )}
            {tournament.status === 'finished' && me?.place != null && (
                <button type="button" onClick={() => setCelebrating(true)} data-testid="celebrate-again"
                        className="self-center px-4 py-2 rounded-full bg-amber-700 text-white font-bold hover:bg-amber-600 cursor-pointer">
                    {t(me.place <= 3 ? 'celebration.again' : 'celebration.results')}
                </button>
            )}
            {celebrating && me?.place != null && (
                <TournamentCelebration place={me.place} title={tournamentTitle(tournament, t)} size={tournament.size}
                                       rows={tournamentRows(tournament, t, myName || undefined)} stats={tournamentStats(tournament)} summary={tournamentSummary(tournament)}
                                       onClose={closeCelebration}/>
            )}
        </div>
    );
}
