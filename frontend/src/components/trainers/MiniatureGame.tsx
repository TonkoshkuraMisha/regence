// --- FILE: frontend/src/components/trainers/MiniatureGame.tsx ---
// "Miniatures" (task 27.9): a short library game that ended in mate. The position before the last move - find
// the mate (any mating move counts, not only the game move). After the answer the board does not freeze: a correct move stays on
// the board, for a wrong one the game move arrow is visible; the position can be played on (usePositionExplorer). And a link to the game.
// Data: GET /library/miniatures (services/library.ts -> src/api/library.py, src/services/miniatures.py): library games that ended in mate
// within MAX_PLIES plies. Launched from TrainersPage.tsx (the miniatures trainer); 10 points for each mate found.
// Layout: the quiz is played on the main board (board/MainBoardLayout.tsx, task 48.40).

import {useEffect, useState} from 'react';
import {Link} from 'react-router-dom';
import {Chess} from 'chess.js';
import {useI18n} from '../../i18n';
import {PuzzleBoard} from '../puzzles/PuzzleBoard';
import {MainBoardLayout} from '../board/MainBoardLayout';
import {ExplorerControls, usePositionExplorer} from '../puzzles/usePositionExplorer';
import {libraryApi} from '../../services/library';
import type {LibraryMiniature} from '../../services/library';
import {ReservedSlot} from '../ReservedSlot';
import {buttonClasses} from '../ui/Button';
import {uciMove, uciSquares} from '../../services/uci';

/** Positions per attempt; goes to the server as count. */
export const MINIATURE_ROUNDS = 10;

/** Game props: seed (same seed - same set) and onFinish(score, mistakes). */
interface Props {
    seed: number;
    onFinish: (score: number, mistakes: number) => void;
}

/** Whether the move uci gives mate in the position fen. */
export function isMate(fen: string, uci: string): boolean {
    const game = new Chess(fen);
    try {
        game.move(uciMove(uci, 'q'));
    } catch {
        return false;
    }
    return game.isCheckmate();
}

/** An attempt of MINIATURE_ROUNDS positions; while the set loads or loading failed, a placeholder is rendered. */
export function MiniatureGame({seed, onFinish}: Props) {
    const {t} = useI18n();
    const [items, setItems] = useState<LibraryMiniature[] | null>(null);
    const [failed, setFailed] = useState(false);
    const [index, setIndex] = useState(0);
    const [verdict, setVerdict] = useState<{ ok: boolean; move: string } | null>(null);
    const [score, setScore] = useState({correct: 0, wrong: 0});
    const explorer = usePositionExplorer();

    useEffect(() => {
        let alive = true;
        libraryApi.miniatures(MINIATURE_ROUNDS, seed)
            .then((body) => alive && setItems(body.miniatures))
            .catch(() => alive && setFailed(true));
        return () => {
            alive = false;
        };
    }, [seed]);

    if (failed) return <p className="text-sm text-rose-300">{t('trainers.memory.noPositions')}</p>;
    if (!items) return <p className="text-sm text-boxwood/70">{t('trainers.memory.loading')}</p>;
    const item = items[index];
    if (!item) return <p className="text-sm text-rose-300" data-testid="miniature-empty">{t('trainers.memory.noPositions')}</p>;
    const white = item.fen.split(' ')[1] === 'w';

    const onMove = (uci: string) => {
        if (verdict) {
            explorer.play(uci);
            return;
        }
        const ok = isMate(item.fen, uci);
        setVerdict({ok, move: uci});
        setScore((s) => (ok ? {...s, correct: s.correct + 1} : {...s, wrong: s.wrong + 1}));
        // A correct move is put on the board; a wrong one is not: from the task position the game move arrow is visible, it can be played.
        explorer.start(item.fen, ok ? [uci] : []);
    };
    const next = () => {
        if (index + 1 >= items.length) {
            onFinish(score.correct * 10, score.wrong);
            return;
        }
        setIndex((i) => i + 1);
        setVerdict(null);
        explorer.stop();
    };
    // The game move arrow - only while the board shows the task position (after a wrong answer).
    const shown = verdict && !verdict.ok && explorer.plies === 0 ? item.answer : null;

    return (
        <MainBoardLayout
            testId="miniature-game"
            orientation={white ? 'white' : 'black'}
            board={(sidePx) => (
                <PuzzleBoard sidePx={sidePx} fen={explorer.fen ?? item.fen} orientation={white ? 'white' : 'black'} interactive onMove={onMove}
                             lastMove={explorer.lastMove} sound={explorer.active}
                             arrows={shown ? [{...uciSquares(shown), color: 'yellow'}] : []}/>
            )}
            left={(
                <div className="flex flex-col gap-3 min-w-0 text-boxwood-light">
                    <div className="flex flex-wrap items-baseline gap-3">
                        <span className="font-bold text-amber-200">{t('trainers.calc.question', {n: index + 1, total: items.length})}</span>
                        <span className="text-sm" data-testid="quiz-score">{t('trainers.coord.score', {score: score.correct, mistakes: score.wrong})}</span>
                    </div>
                    <ReservedSlot lines={3}>
                        <p className="text-sm text-boxwood/80" data-testid="miniature-players">
                            {item.white} — {item.black}{item.year ? `, ${item.year}` : ''}
                        </p>
                        <p className="text-lg">{t(white ? 'trainers.miniaturePromptWhite' : 'trainers.miniaturePromptBlack', {moves: Math.ceil((item.moves.length + 1) / 2)})}</p>
                    </ReservedSlot>
                </div>
            )}
            right={(
                <div className="flex flex-col gap-3 min-w-0 text-boxwood-light">
                    <ExplorerControls explorer={explorer}/>
                    {verdict && (
                        <div className="flex flex-wrap items-center gap-3">
                            <span className={verdict.ok ? 'text-emerald-300 font-bold' : 'text-rose-300 font-bold'} data-testid="miniature-verdict">
                                {t(verdict.ok ? 'trainers.miniatureRight' : 'trainers.miniatureWrong')}
                            </span>
                            <button type="button" onClick={next} data-testid="quiz-next" className={buttonClasses('primary', 'lg')}>
                                {t(index + 1 >= items.length ? 'trainers.memory.finish' : 'trainers.memory.next')}
                            </button>
                            <Link to={`/library/game/${item.id}`} className="text-sm text-amber-300 hover:underline" data-testid="miniature-game-link">
                                {t('trainers.structureGame')}
                            </Link>
                        </div>
                    )}
                </div>
            )}
        />
    );
}
