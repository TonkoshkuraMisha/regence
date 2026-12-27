// --- FILE: frontend/src/components/trainers/StructureQuiz.tsx ---
// "Recognise the structure" (task 27.9, trainer 19.1): a position from a library game (or a teaching skeleton) -> the name of the pawn
// structure out of four. After the answer - a link to the game the position was taken from, and a free board: the position can be
// played out for both sides (owner decision 18.11, usePositionExplorer; a teaching skeleton without kings is not accepted by chess.js -
// then the board simply remains a display).
// Data: GET /library/structure-quiz (services/library.ts -> src/api/library.py, src/services/structure_quiz.py); names - the structures.* catalogue,
// plans - structurePlans.*. Launched from TrainersPage.tsx (trainers structure_quiz and plan_quiz); 10 points for a correct answer.
// Layout: the quiz is played on the main board (board/MainBoardLayout.tsx, task 48.40).

import {useEffect, useState} from 'react';
import {Link} from 'react-router-dom';
import {useI18n} from '../../i18n';
import {PuzzleBoard} from '../puzzles/PuzzleBoard';
import {MainBoardLayout} from '../board/MainBoardLayout';
import {ExplorerControls, usePositionExplorer} from '../puzzles/usePositionExplorer';
import {libraryApi} from '../../services/library';
import type {StructureCode, StructureQuestion} from '../../services/library';
import {buttonClasses} from '../ui/Button';
import {AnswerMark, verdictOf} from '../ui/AnswerMark';

/** Questions per attempt; goes to the server as count. */
export const STRUCTURE_ROUNDS = 10;

/** Game props: seed, onFinish(score, mistakes) and the question variant. */
interface Props {
    seed: number;
    onFinish: (score: number, mistakes: number) => void;
    /** "Find the plan" (27.9): the options are typical structure plans, not their names. */
    variant?: 'name' | 'plan';
}

/** An attempt of STRUCTURE_ROUNDS questions; while questions load or loading failed, a placeholder is rendered. */
export function StructureQuiz({seed, onFinish, variant = 'name'}: Props) {
    const {t} = useI18n();
    const [questions, setQuestions] = useState<StructureQuestion[] | null>(null);
    const [failed, setFailed] = useState(false);
    const [index, setIndex] = useState(0);
    const [picked, setPicked] = useState<string | null>(null);
    const [score, setScore] = useState({correct: 0, wrong: 0});
    const explorer = usePositionExplorer();

    useEffect(() => {
        let alive = true;
        libraryApi.structureQuiz(STRUCTURE_ROUNDS, seed)
            .then((body) => alive && setQuestions(body.questions))
            .catch(() => alive && setFailed(true));
        return () => {
            alive = false;
        };
    }, [seed]);

    if (failed) return <p className="text-sm text-rose-300">{t('trainers.memory.noPositions')}</p>;
    if (!questions) return <p className="text-sm text-boxwood/70">{t('trainers.memory.loading')}</p>;
    const quiz = questions[index];
    if (!quiz) return <p className="text-sm text-rose-300">{t('trainers.memory.noPositions')}</p>;

    const answer = (id: string) => {
        if (picked) return;
        setPicked(id);
        setScore((s) => (id === quiz.answer ? {...s, correct: s.correct + 1} : {...s, wrong: s.wrong + 1}));
    };
    const next = () => {
        if (index + 1 >= questions.length) {
            onFinish(score.correct * 10, score.wrong);
            return;
        }
        setIndex((i) => i + 1);
        setPicked(null);
        explorer.stop();
    };
    const name = (code: StructureCode) => t(`structures.${code}`);
    const option = (code: StructureCode) => (variant === 'plan' ? t(`structurePlans.${code}`) : name(code));

    return (
        <MainBoardLayout
            testId="structure-quiz"
            orientation="white"
            board={(sidePx) => (
                <PuzzleBoard sidePx={sidePx} fen={explorer.fen ?? quiz.fen} orientation="white" interactive={Boolean(picked)} sound={false}
                             lastMove={explorer.lastMove}
                             onMove={(uci) => {
                             if (explorer.active) explorer.play(uci);
                             else explorer.start(quiz.fen, [uci]);
                             }}/>
            )}
            left={(
                <div className="flex flex-col gap-3 min-w-0 text-boxwood-light">
                    <div className="flex flex-wrap items-baseline gap-3">
                        <span className="font-bold text-amber-200">{t('trainers.calc.question', {n: index + 1, total: questions.length})}</span>
                        <span className="text-sm" data-testid="quiz-score">{t('trainers.coord.score', {score: score.correct, mistakes: score.wrong})}</span>
                    </div>
                    <p className="text-lg">{t(variant === 'plan' ? 'trainers.planPrompt' : 'trainers.structurePrompt')}</p>
                </div>
            )}
            right={(
                <div className="flex flex-col gap-3 min-w-0 text-boxwood-light">
                    <ExplorerControls explorer={explorer}/>
                    <div className={`grid gap-2 ${variant === 'plan' ? '' : 'sm:grid-cols-2'}`}>
                        {quiz.options.map((code) => {
                            const tone = !picked ? 'bg-black/40 border-amber-800/60 hover:border-amber-400'
                                : code === quiz.answer ? 'bg-emerald-800 border-emerald-400' : code === picked ? 'bg-rose-900 border-rose-500' : 'bg-black/30 border-transparent opacity-60';
                            return (
                                <button key={code} type="button" onClick={() => answer(code)} data-testid={`quiz-option-${code}`}
                                        className={`px-3 py-2 rounded-lg border text-left ${variant === 'plan' ? 'text-sm' : 'font-bold'} ${tone}`}>
                                    <AnswerMark verdict={verdictOf(code, quiz.answer, picked)}/>{option(code)}
                                </button>
                            );
                        })}
                    </div>
                    {picked && variant === 'plan' && (
                        <p className="text-sm text-amber-200" data-testid="plan-verdict">{t('trainers.planVerdict', {name: name(quiz.answer)})}</p>
                    )}
                    {picked && (
                        <div className="flex flex-wrap items-center gap-3">
                            <button type="button" onClick={next} data-testid="quiz-next" className={buttonClasses('primary', 'lg')}>
                                {t(index + 1 >= questions.length ? 'trainers.memory.finish' : 'trainers.memory.next')}
                            </button>
                            {quiz.game_id !== null && (
                                <Link to={`/library/game/${quiz.game_id}`} className="text-sm text-amber-300 hover:underline" data-testid="structure-game-link">
                                    {t('trainers.structureGame')}
                                </Link>
                            )}
                        </div>
                    )}
                </div>
            )}
        />
    );
}
