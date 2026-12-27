// Repertoire review (task 20.2): /repertoire/:id/drill (the route is in App.tsx).
// "Review" is scheduled cards (SM-2) and new ones within the daily quota; "Learn new" first shows
// one's own moves, then checks; a mistake returns the card to the end of the session (a repeat does not change the schedule).
// "Play against the repertoire": the opponent replies with moves from the repertoire (more often the ones popular with people), and the player must
// stay in their own lines. Data is services/repertoire.ts: GET /repertoires/{id}/drill, POST .../drill/answer,
// POST .../opponent (src/services/repertoire_drill.py); the tree for playing against the repertoire is taken from the loaded
// Repertoire (followLine/edgesFrom).
// Layout: every mode plays on the main board (board/MainBoardLayout.tsx, task 48.40); an idle session shows the
// starting position.

import {useCallback, useEffect, useMemo, useState} from 'react';
import type {ReactNode} from 'react';
import {Link, useParams} from 'react-router-dom';
import {Chess} from 'chess.js';
import {ArrowLeft, RotateCcw} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {edgesFrom, followLine, repertoireApi} from '../../services/repertoire';
import type {DrillCard, DrillStats, Repertoire} from '../../services/repertoire';
import {PuzzleBoard} from '../puzzles/PuzzleBoard';
import {MainBoardColumn, MainBoardLayout} from '../board/MainBoardLayout';
import type {BoardArrow} from '../puzzles/PuzzleBoard';
import {numberedMoves} from '../../services/moveNumbers';
import {buttonClasses} from '../ui/Button';
import {uciMove, uciSquares} from '../../services/uci';

// Page mode; card phase (show is showing the answer in "Learn new", ask is waiting for a move, right/wrong is the review);
// a card in the session queue with a repeat-after-mistake flag (retry does not affect the schedule).
type Mode = 'review' | 'learn' | 'play';
type Phase = 'show' | 'ask' | 'right' | 'wrong';
type QueuedCard = DrillCard & { retry: boolean };

// Styles of the mode tab and the page's shared button (extracted so as not to repeat long class strings).
const TAB = (active: boolean) =>
    `px-3 py-1.5 rounded text-sm border ${active ? 'bg-amber-800 border-amber-400 text-white' : 'bg-black/30 border-amber-900/50 hover:border-amber-600'}`;
const BUTTON = 'px-3 py-1.5 rounded bg-amber-700 text-white font-bold text-sm disabled:opacity-50';

/** Plays a UCI line from the starting position: the FEN, the moves in SAN and the last move for highlighting. */
function replay(line: string[]): { fen: string; sans: string[]; last: { from: string; to: string } | null } {
    const game = new Chess();
    const sans: string[] = [];
    let last: { from: string; to: string } | null = null;
    for (const uci of line) {
        const move = game.move(uciMove(uci));
        sans.push(move.san);
        last = {from: move.from, to: move.to};
    }
    return {fen: game.fen(), sans, last};
}

/** Board arrows for a list of UCI moves of one colour (correct answers are green, a mistake is red). */
const arrowsOf = (ucis: string[], color: BoardArrow['color']): BoardArrow[] =>
    ucis.map((uci) => ({...uciSquares(uci), color}));

/** Repertoire summary row: learned / learning / new / due / new left for today. */
function StatsLine({stats}: { stats: DrillStats }) {
    const {t} = useI18n();
    return (
        <p className="text-sm text-boxwood/85" data-testid="drill-stats">
            {t('repertoire.drill.stats', {learned: stats.learned, learning: stats.learning, fresh: stats.new, due: stats.due, left: stats.new_left})}
        </p>
    );
}

/**
 * Card session ("Review" and "Learn new"): a queue from the server, the answer is checked on the server (answer).
 * A correct answer the first time counts in the result; a mistake puts a copy of the card (retry) at the end of the queue.
 */
function CardsSession({rep, mode}: { rep: Repertoire; mode: 'review' | 'learn' }) {
    const {t} = useI18n();
    const [queue, setQueue] = useState<QueuedCard[] | null>(null);
    const [stats, setStats] = useState<DrillStats | null>(null);
    const [phase, setPhase] = useState<Phase>('ask');
    const [tally, setTally] = useState({right: 0, wrong: 0});
    const [error, setError] = useState<UiMessage | null>(null);
    const [busy, setBusy] = useState(false);

    const load = useCallback(() => {
        setQueue(null);
        setTally({right: 0, wrong: 0});
        setError(null);
        repertoireApi.drill(rep.id, mode).then((r) => {
            setStats(r.stats);
            setQueue(r.cards.map((c) => ({...c, retry: false})));
            setPhase(mode === 'learn' ? 'show' : 'ask');
        }).catch((err) => setError(errorMessage(err, 'common.networkError')));
    }, [rep.id, mode]);
    useEffect(load, [load]);

    if (error) return <SessionShell rep={rep}><p role="alert" className="text-rose-300">{renderUiMessage(error, t)}</p></SessionShell>;
    if (!queue) return <SessionShell rep={rep}><p className="text-boxwood/70">{t('repertoire.loading')}</p></SessionShell>;
    const card = queue[0];
    if (!card) {
        return (
            <SessionShell rep={rep}>
            <div className="flex flex-col gap-2" data-testid="drill-done">
                {stats && <StatsLine stats={stats}/>}
                <p className="font-bold text-amber-200">
                    {tally.right + tally.wrong === 0 ? t(mode === 'learn' ? 'repertoire.drill.noNew' : 'repertoire.drill.nothingDue')
                        : t('repertoire.drill.sessionDone', {right: tally.right, wrong: tally.wrong})}
                </p>
                <button type="button" onClick={load} className={`${BUTTON} self-start`}>{t('repertoire.drill.again')}</button>
            </div>
            </SessionShell>
        );
    }

    const before = replay(card.line);
    const answerUcis = card.answers.map((a) => a.uci);
    const next = () => {
        setQueue((q) => q && q.slice(1));
        setPhase(mode === 'learn' && !queue[1]?.retry ? 'show' : 'ask');
    };
    const onMove = async (uci: string) => {
        if (phase !== 'ask' || busy) return;
        setBusy(true);
        try {
            const result = await repertoireApi.answer(rep.id, card.position, uci, card.retry);
            setStats(result.stats);
            if (result.correct) {
                setPhase('right');
                if (!card.retry) setTally((x) => ({...x, right: x.right + 1}));
            } else {
                setPhase('wrong');
                if (!card.retry) setTally((x) => ({...x, wrong: x.wrong + 1}));
                setQueue((q) => q && [...q, {...card, retry: true}]);
            }
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        } finally {
            setBusy(false);
        }
    };
    const reveal = phase === 'show' || phase === 'wrong' || phase === 'right';

    return (
        <MainBoardLayout
            testId="drill-card"
            orientation={rep.color}
            board={(sidePx) => (
                <PuzzleBoard sidePx={sidePx} fen={card.fen} orientation={rep.color} interactive={phase === 'ask'} onMove={(uci) => void onMove(uci)}
                             lastMove={before.last} arrows={reveal ? arrowsOf(answerUcis, phase === 'wrong' ? 'red' : 'green') : []}/>
            )}
            left={(
                null
            )}
            right={(
                <div className="min-w-0 text-boxwood-light flex-1 min-w-0 flex flex-col gap-2 text-sm">
                    {stats && <StatsLine stats={stats}/>}
                    <p className="font-mono text-xs text-boxwood/80" data-testid="drill-line">
                        {card.line.length ? numberedMoves(before.sans).join(' ') : t('repertoire.startPosition')}
                    </p>
                    <p className="font-bold text-amber-200" data-testid="drill-prompt">
                        {phase === 'show' && t('repertoire.drill.showPrompt')}
                        {phase === 'ask' && t(card.retry ? 'repertoire.drill.retryPrompt' : 'repertoire.drill.askPrompt')}
                        {phase === 'right' && t('repertoire.drill.right')}
                        {phase === 'wrong' && t('repertoire.drill.wrong', {moves: card.answers.map((a) => a.san).join(', ')})}
                    </p>
                    {reveal && card.answers.some((a) => a.comment) && (
                        <ul className="text-xs text-boxwood/85 flex flex-col gap-1">
                            {card.answers.filter((a) => a.comment).map((a) => <li key={a.uci}><b className="font-mono">{a.san}</b> — {a.comment}</li>)}
                        </ul>
                    )}
                    {phase === 'show' && (
                        <button type="button" onClick={() => setPhase('ask')} className={`${BUTTON} self-start`} data-testid="drill-check">
                            {t('repertoire.drill.checkMe')}
                        </button>
                    )}
                    {(phase === 'right' || phase === 'wrong') && (
                        <button type="button" onClick={next} className={`${BUTTON} self-start`} data-testid="drill-next">{t('repertoire.drill.next')}</button>
                    )}
                    <p className="text-xs text-boxwood/60">{t('repertoire.drill.left', {n: queue.length})}</p>
                </div>
            )}
        />
    );
}

/**
 * "Play against the repertoire": the player moves only along their own tree edges, the opponent's replies are requested from the server.
 * Leaving the repertoire highlights the correct moves; when the player has no moves of their own in a position, the line is finished.
 */
function PlaySession({rep}: { rep: Repertoire }) {
    const {t} = useI18n();
    const [line, setLine] = useState<string[]>([]);
    const [state, setState] = useState<'play' | 'left' | 'end' | 'done'>('play');
    const [wrongMove, setWrongMove] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<UiMessage | null>(null);
    const myTurnWhite = rep.color === 'white';

    const position = useMemo(() => replay(line), [line]);
    const follow = followLine(rep, line);
    const inTree = follow.known === line.length;
    const mine = inTree ? edgesFrom(rep, follow.position).filter((e) => e.mine) : [];
    const whiteToMove = line.length % 2 === 0;
    const myTurn = whiteToMove === myTurnWhite;

    const askOpponent = useCallback(async (moves: string[]) => {
        setBusy(true);
        setError(null);
        try {
            const r = await repertoireApi.opponent(rep.id, moves);
            if (r.reply) setLine([...moves, r.reply]);
            else setState('done');
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        } finally {
            setBusy(false);
        }
    }, [rep.id]);

    const restart = useCallback(() => {
        setLine([]);
        setState('play');
        setWrongMove(null);
        if (!myTurnWhite) void askOpponent([]);
    }, [askOpponent, myTurnWhite]);
    useEffect(restart, [restart]);

    useEffect(() => {
        if (state === 'play' && myTurn && !busy && mine.length === 0 && line.length > 0) setState('end');
    }, [state, myTurn, busy, mine.length, line.length]);

    const onMove = (uci: string) => {
        if (state !== 'play' || !myTurn || busy) return;
        if (!mine.some((e) => e.uci === uci)) {
            setWrongMove(uci);
            setState('left');
            return;
        }
        const moves = [...line, uci];
        setLine(moves);
        void askOpponent(moves);
    };

    const status = state === 'left' ? t('repertoire.drill.leftRepertoire', {moves: mine.map((e) => e.san).join(', ')})
        : state === 'end' ? t('repertoire.drill.lineEnd')
            : state === 'done' ? t('repertoire.drill.lineDone')
                : busy ? t('repertoire.drill.opponentThinking') : t('repertoire.drill.yourMove');

    return (
        <MainBoardLayout
            testId="drill-play"
            orientation={rep.color}
            board={(sidePx) => (
                <PuzzleBoard sidePx={sidePx} fen={position.fen} orientation={rep.color} interactive={state === 'play' && myTurn && !busy} onMove={onMove}
                             lastMove={position.last}
                             arrows={state === 'left' ? [...arrowsOf(mine.map((e) => e.uci), 'green'), ...arrowsOf(wrongMove ? [wrongMove] : [], 'red')] : []}/>
            )}
            left={(
                null
            )}
            right={(
                <div className="min-w-0 text-boxwood-light flex-1 min-w-0 flex flex-col gap-2 text-sm">
                    <p className="font-bold text-amber-200" data-testid="drill-play-status">{status}</p>
                    {line.length > 0 && <p className="font-mono text-xs text-boxwood/80" data-testid="drill-play-line">{numberedMoves(position.sans).join(' ')}</p>}
                    {error && <p role="alert" className="text-rose-300">{renderUiMessage(error, t)}</p>}
                    <div className="flex flex-wrap gap-2">
                        {state === 'left' && (
                            <button type="button" onClick={() => {
                                setState('play');
                                setWrongMove(null);
                            }} className={BUTTON} data-testid="drill-play-retry">{t('repertoire.drill.tryAgain')}</button>
                        )}
                        <button type="button" onClick={restart} className={buttonClasses('secondary', 'md')}
                                data-testid="drill-play-restart">
                            <RotateCcw size={14}/> {t('repertoire.drill.restart')}
                        </button>
                    </div>
                </div>
            )}
        />
    );
}

/** The session's shell while it has no card on the board (loading, an error, the session's end): the starting position. */
function SessionShell({rep, children}: { rep: Repertoire; children: ReactNode }) {
    return (
        <MainBoardLayout
            orientation={rep.color}
            board={(sidePx) => (
                <PuzzleBoard sidePx={sidePx} fen={START_FEN} orientation={rep.color} interactive={false} onMove={() => undefined}/>
            )}
            left={null}
            right={children}
        />
    );
}

/** The starting position the idle session shows. */
const START_FEN = new Chess().fen();

/** Review page: loads the repertoire and switches three modes; a mode tab resets the session (key). */
export function RepertoireDrillPage() {
    const {t} = useI18n();
    const {repertoireId = ''} = useParams<{ repertoireId: string }>();
    const id = Number(repertoireId);
    const [rep, setRep] = useState<Repertoire | null>(null);
    const [mode, setMode] = useState<Mode>('review');
    const [error, setError] = useState<UiMessage | null>(null);

    useEffect(() => {
        repertoireApi.get(id).then(setRep).catch((err) => setError(errorMessage(err, 'common.networkError')));
    }, [id]);

    if (error) return <p role="alert" className="p-4 text-rose-300">{renderUiMessage(error, t)}</p>;
    if (!rep) return <p className="p-4 text-boxwood/70">{t('repertoire.loading')}</p>;
    const title = rep.name || (rep.starter ? t(`repertoire.starters.${rep.starter}.name`) : t('repertoire.untitled'));

    return (
        // Every mode plays on the main board (task 48.40): the way back, the title, the tabs and the mode's hint head the
        // shell's left column, the session adds its line and controls.
        <div className="contents" data-testid="repertoire-drill">
            <MainBoardColumn content={(
                <div className="flex flex-col gap-3 text-boxwood-light">
                        <Link to={`/repertoire/${rep.id}`} className="text-sm text-amber-400 hover:underline flex items-center gap-1">
                            <ArrowLeft size={14}/> {title}
                        </Link>
                        <h1 className="text-2xl font-bold text-amber-200">{t('repertoire.drill.title')}</h1>
                        <div className="flex flex-wrap gap-1.5" role="tablist">
                            {(['review', 'learn', 'play'] as const).map((m) => (
                                <button key={m} type="button" role="tab" aria-selected={mode === m} onClick={() => setMode(m)}
                                        data-testid={`drill-tab-${m}`} className={TAB(mode === m)}>
                                    {t(`repertoire.drill.modes.${m}`)}
                                </button>
                            ))}
                        </div>
                        <p className="text-sm text-boxwood/75">{t(`repertoire.drill.hints.${mode}`)}</p>
                </div>
            )}>
                {mode === 'play' ? <PlaySession rep={rep}/> : <CardsSession key={mode} rep={rep} mode={mode}/>}
            </MainBoardColumn>
        </div>
    );
}
