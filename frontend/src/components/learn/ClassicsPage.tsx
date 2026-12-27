// --- FILE: frontend/src/components/learn/ClassicsPage.tsx ---
// Annotated master games (task 14.7): /learn/classics is a collection, /learn/classics/:id is a game viewer.
// The collection (task 48.31, owner request of 24.12) has a part per century (CLASSIC_ERAS), each with the bar of the games
// played to the end (the number of games for a guest); a game is a position card - the position of its first stop from
// the side to move there, the players, the event, year and result, the number of stops, "Completed" and the action.
// The viewer:
// an intro text, moves with coach comments, a "with stops" mode (before a key move, "what would you play?",
// points as in "Guess the master's move"), a final text at the end. The page starts with stops unless the link is a
// demonstration (?stops=off, classicLink with demo - the Big course "demo" step).
// Data: games and reviews are content/classics (loadAllClassics, loadClassic, scoreStop); comment text and arrows are services/coach.ts
// (coachText, coachArrows); progress is lessonProgress: the lesson "classics-<id>" is marked when the player reaches the end of the game.
// The pages are wired in App.tsx.
// Layout: a game is replayed on the main board with its players on the bars (board/MainBoardLayout.tsx, task 48.40).

import {useEffect, useMemo, useRef, useState} from 'react';
import {Link, useParams, useSearchParams} from 'react-router-dom';
import {Chess} from 'chess.js';
import {ArrowLeft, ChevronFirst, ChevronLast, ChevronLeft, ChevronRight, Check} from 'lucide-react';
import {Badge, Card, CardGrid, Glyph, Page, PageHeader, PositionCard, ProgressBar, Section} from '../ui';
import {useI18n} from '../../i18n';
import {coachArrows, coachText} from '../../services/coach';
import {getToken} from '../../services/authToken';
import {fetchLessonProgress, saveLessonProgress} from '../../services/lessonProgress';
import type {LessonProgress} from '../../services/lessonProgress';
import {CLASSIC_ERAS, classicLink, eraOf, firstStopPreview, loadAllClassics, loadClassic, progressId, scoreStop, startsWithStops} from '../../content/classics';
import type {ClassicEra, ClassicGame} from '../../content/classics';
import {PuzzleBoard} from '../puzzles/PuzzleBoard';
import {MainBoardLayout} from '../board/MainBoardLayout';
import type {BoardArrow} from '../puzzles/PuzzleBoard';
import {useMoveNavigationKeys} from '../chessboard/hooks/useMoveNavigationKeys';
import {showFailure} from '../../services/failures';
import {buttonClasses} from '../ui/Button';
import {uciMove, uciSquares} from '../../services/uci';

/** Coach arrow colour by its kind: best move, threat, idea. */
const ARROW_COLORS: Record<string, BoardArrow['color']> = {best: 'green', threat: 'red', idea: 'blue'};

/** Game label "White - Black" for the list and the heading. */
function title(game: ClassicGame): string {
    return `${game.white} — ${game.black}`;
}

/** Evaluation in pawns with a sign; an absolute value from 50000 is a nominal mate ("+#" / "-#"). */
function evalText(cp: number): string {
    if (Math.abs(cp) >= 50000) return cp > 0 ? '+#' : '-#';
    return `${cp >= 0 ? '+' : ''}${(cp / 100).toFixed(1)}`;
}

/** Collection of master games; completed ones (by a signed-in player's progress) have a checkmark. */
/** One game as a position card: its first stop's position, the players, the event, year and result, the number of stops. */
function GameCard({game, done}: { game: ClassicGame; done: boolean }) {
    const {t, tp} = useI18n();
    const preview = firstStopPreview(game);
    const caption = [[game.event, game.year].filter(Boolean).join(', '), game.result].filter(Boolean).join(' · ');
    const badge = done ? <Badge tone="success" icon={<Check size={12}/>}>{t('learn.completed')}</Badge> : undefined;
    if (!preview) {
        // Every game has stops (the content test); one without stays reachable, as a card without a diagram.
        return <Card to={classicLink(game.id)} testId={`classic-${game.id}`} title={title(game)} description={caption} badge={badge}/>;
    }
    return (
        <PositionCard fen={preview.fen} orientation={preview.orientation} to={classicLink(game.id)} testId={`classic-${game.id}`}
                      title={title(game)} caption={caption} description={tp('classics.stopsTask', game.stops.length)}
                      badge={badge} action={t(done ? 'learn.review' : 'learn.start')}/>
    );
}

/** A part of the collection: its century as the heading, the bar of the games played to the end (signed in) or their number. */
function EraSection({era, games, progress, signedIn}: {
    era: ClassicEra | null; games: ClassicGame[]; progress: Record<string, LessonProgress>; signedIn: boolean;
}) {
    const {t, tp} = useI18n();
    const done = (game: ClassicGame) => Boolean(progress[progressId(game.id)]?.completed);
    // A game outside CLASSIC_ERAS (refused by the content test) still shows, in a part headed by the collection's title.
    const heading = era ? t(`classics.${era}`) : t('classics.title');
    return (
        <Section title={heading} testId={`classics-${era ?? 'other'}`}
                 beside={signedIn
                     ? <div className="w-40"><ProgressBar value={games.filter(done).length} max={games.length} label={heading}/></div>
                     : <span className="text-xs text-boxwood/70">{tp('classics.gamesCount', games.length)}</span>}>
            <CardGrid>
                {games.map((game) => <GameCard key={game.id} game={game} done={done(game)}/>)}
            </CardGrid>
        </Section>
    );
}

export function ClassicsPage() {
    const {t} = useI18n();
    const [games, setGames] = useState<ClassicGame[]>([]);
    const [progress, setProgress] = useState<Record<string, LessonProgress>>({});
    const signedIn = Boolean(getToken());
    useEffect(() => {
        void loadAllClassics().then(setGames);
        const token = getToken();
        if (token) {
            fetchLessonProgress(token)
                .then((items) => setProgress(Object.fromEntries(items.map((p) => [p.lesson_id, p]))))
                .catch(showFailure('learn.progressNotLoaded'));
        }
    }, []);
    const parts: { era: ClassicEra | null; games: ClassicGame[] }[] = [
        ...CLASSIC_ERAS.map(({id}) => ({era: id, games: games.filter((game) => eraOf(game) === id)})),
        {era: null, games: games.filter((game) => !eraOf(game))},
    ];
    return (
        <Page testId="classics-page">
            <Link to="/learn" className="text-sm text-amber-400 hover:underline flex items-center gap-1 self-start"><ArrowLeft size={14}/> {t('learn.title')}</Link>
            <PageHeader title={t('classics.title')} icon={<Glyph name="scroll" size={28}/>} description={t('classics.intro')}/>
            {parts.filter((part) => part.games.length > 0).map((part) => (
                <EraSection key={part.era ?? 'other'} era={part.era} games={part.games} progress={progress} signedIn={signedIn}/>
            ))}
        </Page>
    );
}

/** An open stop: ply is the ply before which the question is asked; answer is the player's move (uci) after answering; score is the points for it. */
type StopState = { ply: number; answer: string | null; score: number | null };

/**
 * Game viewer. In the "with stops" mode, a step through a key move first asks for the player's move and rates it by the evaluations
 * of the alternatives (scoreStop); a repeat pass of the same stop does not ask the question. Progress is written on the last move.
 */
export function ClassicGamePage() {
    const {t, language} = useI18n();
    const {gameId = ''} = useParams<{ gameId: string }>();
    const [game, setGame] = useState<ClassicGame | null | undefined>(undefined);
    const [ply, setPly] = useState(0);
    const navigation = useRef<{ goTo: (target: number) => void; ply: number; total: number } | null>(null);
    const [searchParams] = useSearchParams();
    const [withStops, setWithStops] = useState(() => startsWithStops(searchParams));
    const [stop, setStop] = useState<StopState | null>(null);
    const [scores, setScores] = useState<Record<number, number>>({});

    useEffect(() => {
        setGame(undefined);
        setPly(0);
        setStop(null);
        setScores({});
        setWithStops(startsWithStops(searchParams));
        void loadClassic(gameId).then(setGame);
    }, [gameId, searchParams]);

    const positions = useMemo(() => {
        if (!game) return [];
        const chess = new Chess();
        const list = [{fen: chess.fen(), san: '', last: null as { from: string; to: string } | null}];
        for (const uci of game.moves) {
            const move = chess.move(uciMove(uci));
            list.push({fen: chess.fen(), san: move.san, last: {from: move.from, to: move.to}});
        }
        return list;
    }, [game]);

    // The shared move keys (← → ↑ ↓ Home End, useMoveNavigationKeys) page through the game like the buttons below. The
    // hook must run before the early returns, so it reaches goTo through a ref filled once the game is loaded.
    useMoveNavigationKeys({
        first: () => navigation.current?.goTo(0),
        prev: () => navigation.current && navigation.current.goTo(navigation.current.ply - 1),
        next: () => navigation.current && navigation.current.goTo(navigation.current.ply + 1),
        last: () => navigation.current && navigation.current.goTo(navigation.current.total),
    });

    if (game === undefined) return null;
    if (game === null) return <p className="p-4 text-rose-300">{t('learn.notFound')}</p>;

    const total = game.moves.length;
    const stopsByPly = new Map(game.stops.map((s) => [s.ply, s]));
    const atEnd = ply === total;

    const goTo = (target: number) => {
        const next = Math.max(0, Math.min(total, target));
        // A step forward through a key move: first the question "what would you play?".
        if (withStops && next === ply + 1 && stopsByPly.has(ply) && scores[ply] === undefined) {
            setStop({ply, answer: null, score: null});
            return;
        }
        setStop(null);
        setPly(next);
        if (next === total) {
            const token = getToken();
            if (token) saveLessonProgress(token, progressId(game.id), {step: 0, steps_total: 1, completed: true}).catch(showFailure('learn.progressNotSaved'));
        }
    };
    navigation.current = {goTo, ply, total};

    const answer = (uci: string) => {
        if (!stop || stop.answer) return;
        const result = scoreStop(stopsByPly.get(stop.ply)!, uci);
        setStop({...stop, answer: uci, score: result.score});
        setScores((all) => ({...all, [stop.ply]: result.score}));
    };

    const continueGame = () => {
        setStop(null);
        setPly(ply + 1);
    };

    const comment = ply > 0 ? game.comments[String(ply - 1)] : undefined;
    const arrows: BoardArrow[] = stop
        ? (stop.answer
            ? [{...uciSquares(game.moves[stop.ply]), color: 'green'},
                ...(stop.answer !== game.moves[stop.ply] ? [{...uciSquares(stop.answer), color: 'red' as const}] : [])]
            : [])
        : coachArrows(comment).map((a) => ({from: a.from, to: a.to, color: ARROW_COLORS[a.kind]}));
    const answered = Object.values(scores);
    const orientation = game.result === '0-1' ? 'black' : 'white';
    const moveNumber = (index: number) => (index % 2 === 0 ? `${index / 2 + 1}.` : '');

    // The game is replayed on the main board, as a game is played (task 48.40): its story on the left, the moves, the
    // stops and the comments on the right between the players' bars.
    return (
        <MainBoardLayout
            testId="classic-game"
            orientation={orientation}
            players={{white: game.white, black: game.black}}
            board={(sidePx) => (
                <PuzzleBoard sidePx={sidePx} fen={positions[ply].fen} orientation={orientation} interactive={Boolean(stop && !stop.answer)}
                             onMove={answer} lastMove={stop ? positions[ply].last : positions[ply].last} arrows={arrows}/>
            )}
            left={(
                <div className="flex flex-col gap-3 text-boxwood-light">
                    <Link to="/learn/classics" className="text-sm text-amber-400 hover:underline flex items-center gap-1"><ArrowLeft size={14}/> {t('classics.title')}</Link>
                    <div>
                        <h1 className="text-2xl font-bold text-amber-200">{title(game)}</h1>
                        <p className="text-sm text-boxwood/75">{[game.event, game.year].filter(Boolean).join(', ')} · {game.result}</p>
                    </div>
                    {game.intro[language] && (
                        <p className="bg-black/30 rounded p-3 text-boxwood/90" data-testid="classic-intro">{game.intro[language]}</p>
                    )}
                    {atEnd && game.summary[language] && (
                        <p className="bg-black/30 rounded p-3 text-boxwood/90" data-testid="classic-summary">{game.summary[language]}</p>
                    )}
                </div>
            )}
            right={(
                <div className="flex flex-col gap-3 min-w-0 text-boxwood-light">
                    <div className="flex items-center justify-center gap-2">
                        {[
                            {icon: <ChevronFirst size={18}/>, to: 0, label: t('classics.first')},
                            {icon: <ChevronLeft size={18}/>, to: ply - 1, label: t('classics.prev')},
                            {icon: <ChevronRight size={18}/>, to: ply + 1, label: t('classics.next')},
                            {icon: <ChevronLast size={18}/>, to: total, label: t('classics.last')},
                        ].map((b) => (
                            <button key={b.label} type="button" aria-label={b.label} onClick={() => goTo(b.to)}
                                    disabled={Boolean(stop && !stop.answer)}
                                    className="p-2 rounded bg-black/30 border border-amber-900/50 hover:border-amber-500 disabled:opacity-40">
                                {b.icon}
                            </button>
                        ))}
                        <span className="text-xs font-mono text-boxwood/70 ml-2" data-testid="classic-eval">
                            {ply > 0 ? evalText(game.evals[ply - 1]) : '0.0'}
                        </span>
                    </div>
                    <label className="flex items-center gap-2 text-sm">
                        <input type="checkbox" checked={withStops} onChange={(e) => setWithStops(e.target.checked)} data-testid="classic-stops-toggle"/>
                        {t('classics.withStops')}
                    </label>
                    {stop && (
                        <div className="bg-amber-900/40 border border-amber-600 rounded p-3 flex flex-col gap-2" data-testid="classic-stop">
                            <p className="font-bold text-amber-200">
                                {t(stop.ply % 2 === 0 ? 'classics.questionWhite' : 'classics.questionBlack')}
                            </p>
                            {stop.answer && stop.score !== null && (
                                <>
                                    <p data-testid="classic-stop-score">
                                        {t('classics.stopScore', {score: stop.score, san: positions[stop.ply + 1].san})}
                                    </p>
                                    <button type="button" onClick={continueGame} data-testid="classic-stop-continue"
                                            className={buttonClasses('primary', 'md', 'self-start')}>
                                        {t('classics.continue')}
                                    </button>
                                </>
                            )}
                            {!stop.answer && (
                                <button type="button" onClick={continueGame} className="self-start text-sm text-amber-400 hover:underline">
                                    {t('classics.skip')}
                                </button>
                            )}
                        </div>
                    )}
                    {!stop && comment && coachText(comment, t) && (
                        <p className="bg-black/30 rounded p-3 text-sm" data-testid="classic-comment">{coachText(comment, t)}</p>
                    )}
                    <div className="bg-black/20 rounded p-2 text-sm font-mono leading-7 max-h-72 overflow-y-auto" data-testid="classic-moves">
                        {positions.slice(1).map((p, i) => (
                            <span key={i}>
                                {moveNumber(i) && <span className="text-boxwood/50 mr-1">{moveNumber(i)}</span>}
                                <button type="button" onClick={() => { setStop(null); setPly(i + 1); }}
                                        className={`px-1 rounded ${i + 1 === ply ? 'bg-amber-700 text-white' : 'hover:bg-white/10'} ${game.comments[String(i)] ? 'underline decoration-dotted' : ''}`}>
                                    {p.san}
                                </button>{' '}
                            </span>
                        ))}
                    </div>
                    {answered.length > 0 && (
                        <p className="text-xs text-boxwood/80" data-testid="classic-stop-total">
                            {t('classics.stopsTotal', {points: answered.reduce((a, b) => a + b, 0), max: answered.length * 100})}
                        </p>
                    )}
                </div>
            )}
        />
    );
}
