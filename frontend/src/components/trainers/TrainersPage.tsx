// --- FILE: frontend/src/components/trainers/TrainersPage.tsx ---
// Trainers (task 19.1): /train lists all trainers with personal records; /train/:trainerId is level selection, an attempt,
// the result (score, time, mistakes, record) and a chart of the latest attempts.
// Data: services/trainers.ts (records, history and saving an attempt; server - src/api/trainers.py, table trainer_results). Games are scored on the client:
// components live in neighbouring files, pure rules and task generators in frontend/src/trainers/. Without sign-in, results are not saved.
// The top of the page links to the daily workout, then the other sections (SECTIONS: programmes, exam, repertoire, the
// mating-technique trainer, Chess960, mini-games) two to a row, then the drills under their own heading. Wired up in App.tsx.

import {useEffect, useRef, useState} from 'react';
import {Link, useParams} from 'react-router-dom';
import {ArrowLeft, Dumbbell, Trophy} from 'lucide-react';
import {useI18n} from '../../i18n';
import {getToken} from '../../services/authToken';
import {TRAINER_IDS, trainersApi} from '../../services/trainers';
import type {TrainerId, TrainerRecord} from '../../services/trainers';
import {ForkGame, PathGame, TailGame} from './VisionGames';
import {CoordOptionsPicker, CoordinateGame} from './CoordinateGames';
import {RecallGame, RestoreGame} from './MemoryGames';
import {KnightTourGame, PlacementGame} from './BoardPuzzleGames';
import {BlindGame} from './BlindGames';
import {ChecksGame, QuizGame} from './CalcGames';
import {StructureQuiz} from './StructureQuiz';
import {MiniatureGame} from './MiniatureGame';
import {PositionPlanQuiz} from './PositionPlanQuiz';
import type {QuizKind} from './CalcGames';
import {PLACEMENT_PUZZLES, TOUR_SIZES} from '../../trainers/boardPuzzles';
import {COORD_TRAINERS, levelToOptions, optionsToLevel} from '../../trainers/coordinates';
import type {CoordTrainer} from '../../trainers/coordinates';
import {quietFailure, showFailure} from '../../services/failures';
import {buttonClasses} from '../ui/Button';
import {GuestNotice} from '../GuestNotice';

/** Number of levels in the picker (1-10); placement, knight-tour and coordinates trainers have their own list. */
const LEVELS = 10;

/** The training sections linked above the drills: route, test hook and the catalog section with its title and intro. */
const SECTIONS = [
    {to: '/programs', testId: 'trainer-programs', key: 'programs'},
    {to: '/exam', testId: 'trainer-exam', key: 'exam'},
    {to: '/repertoire', testId: 'trainer-repertoire', key: 'repertoire'},
    {to: '/play/960', testId: 'trainer-chess960', key: 'chess960'},
    {to: '/train/mating', testId: 'trainer-mating', key: 'mating'},
    {to: '/train/games', testId: 'trainer-mini-games', key: 'miniGames'},
] as const;

/** Personal records per trainer; a guest gets an empty object and no request is made. */
function useRecords(): Partial<Record<TrainerId, TrainerRecord>> {
    const [records, setRecords] = useState<Partial<Record<TrainerId, TrainerRecord>>>({});
    useEffect(() => {
        if (getToken()) trainersApi.records().then((r) => setRecords(r.records)).catch(quietFailure('trainer records'));
    }, []);
    return records;
}

/** List of all trainers with personal records. */
export function TrainersPage() {
    const {t} = useI18n();
    const records = useRecords();
    return (
        <div className="w-full max-w-4xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="trainers-page">
            <header className="flex items-center gap-2">
                <Dumbbell className="text-amber-400"/>
                <h1 className="text-2xl font-bold text-amber-200">{t('trainers.title')}</h1>
            </header>
            {!getToken() && <GuestNotice text="trainers.loginToSave" compact/>}
            <Link to="/workout" data-testid="trainer-workout"
                  className="bg-amber-900/40 p-4 rounded-lg border-2 border-amber-600 hover:border-amber-400 flex flex-col gap-1">
                <span className="font-bold text-amber-200">{t('workout.title')}</span>
                <span className="text-sm text-boxwood/80">{t('workout.intro')}</span>
            </Link>
            {/* The other sections two to a row; on a phone each is its title and the start of its description, so the
                drills below are not pushed several screens down (visual step 19). */}
            <div className="grid grid-cols-2 gap-3">
                {SECTIONS.map((section) => (
                    <Link key={section.to} to={section.to} data-testid={section.testId}
                          className="bg-acacia-dark p-3 sm:p-4 rounded-lg border border-amber-800 hover:border-amber-500 flex flex-col gap-1">
                        <span className="font-bold text-amber-200">{t(`${section.key}.title`)}</span>
                        <span className="text-sm text-boxwood/80 line-clamp-3 sm:line-clamp-none">{t(`${section.key}.intro`)}</span>
                    </Link>
                ))}
            </div>
            <h2 className="text-lg font-bold text-amber-200 mt-2">{t('trainers.drillsHeading')}</h2>
            <p className="text-boxwood/85 -mt-2">{t('trainers.intro')}</p>
            <div className="grid sm:grid-cols-2 gap-3">
                {TRAINER_IDS.map((id) => (
                    <Link key={id} to={`/train/${id}`} data-testid={`trainer-${id}`}
                          className="bg-acacia p-4 rounded-lg border border-acacia-light/70 hover:border-amber-500 flex flex-col gap-1">
                        <span className="font-bold text-amber-200">{t(`trainers.${id}.title`)}</span>
                        <span className="text-sm text-boxwood/80">{t(`trainers.${id}.rules`)}</span>
                        {records[id] && (
                            <span className="text-xs text-amber-300 flex items-center gap-1">
                                <Trophy size={12}/> {t('trainers.recordLine', {best: records[id]!.best, level: records[id]!.max_level})}
                            </span>
                        )}
                    </Link>
                ))}
            </div>
        </div>
    );
}

/** Chart of the latest results: a line by score, scaled to the maximum; fewer than two points are not drawn. */
function Sparkline({values}: { values: number[] }) {
    if (values.length < 2) return null;
    const max = Math.max(...values, 1);
    const points = values.map((v, i) => `${(i / (values.length - 1)) * 200},${40 - (v / max) * 36}`).join(' ');
    return (
        <svg viewBox="0 0 200 42" className="w-full max-w-xs h-12" role="img" data-testid="trainer-chart">
            <polyline points={points} fill="none" stroke="currentColor" strokeWidth="2" className="text-amber-400"/>
        </svg>
    );
}

/** Attempt result; record: null means the server's record reply has not arrived yet (or the guest is not signed in). */
type Outcome = { score: number; mistakes: number; timeMs: number; record: boolean | null };

/**
 * Trainer page: level or settings selection, game launch, attempt result and chart. seed defines the task sequence
 * (null - no game in progress); the game hands its result to finish, and the attempt is saved for a signed-in player.
 */
export function TrainerPage() {
    const {t} = useI18n();
    const {trainerId = ''} = useParams<{ trainerId: string }>();
    const id = (TRAINER_IDS as readonly string[]).includes(trainerId) ? trainerId as TrainerId : null;
    const [level, setLevel] = useState(1);
    const [seed, setSeed] = useState<number | null>(null);
    const [outcome, setOutcome] = useState<Outcome | null>(null);
    const [history, setHistory] = useState<number[]>([]);
    const startedAt = useRef(0);

    useEffect(() => {
        if (id && getToken()) trainersApi.history(id).then((r) => setHistory(r.results.map((x) => x.score))).catch(quietFailure('trainer history'));
    }, [id]);

    if (!id) return <p className="p-4 text-rose-300">{t('trainers.notFound')}</p>;
    const isCoord = (COORD_TRAINERS as readonly string[]).includes(id);
    // Counting trainers (19.7), structure/plan quizzes and miniatures have no levels.
    const noLevels = id.startsWith('calc_') || id === 'structure_quiz' || id === 'plan_quiz' || id === 'position_plan'
        || id === 'miniatures';

    const start = () => {
        setOutcome(null);
        startedAt.current = Date.now();
        setSeed(Date.now() % 1_000_000);
    };

    const finish = (score: number, mistakes: number) => {
        const timeMs = Date.now() - startedAt.current;
        setSeed(null);
        setOutcome({score, mistakes, timeMs, record: null});
        if (!getToken()) return;
        trainersApi.save({trainer: id, level, score, time_ms: timeMs, mistakes})
            .then((r) => {
                setOutcome({score, mistakes, timeMs, record: r.record});
                setHistory((h) => [...h, score].slice(-50));
            })
            .catch(showFailure('learn.progressNotSaved'));
    };

    return (
        <div className="w-full max-w-5xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="trainer-page">
            <Link to="/train" className="text-sm text-amber-400 hover:underline flex items-center gap-1"><ArrowLeft size={14}/> {t('trainers.title')}</Link>
            <div>
                <h1 className="text-2xl font-bold text-amber-200">{t(`trainers.${id}.title`)}</h1>
                <p className="text-boxwood/85">{t(`trainers.${id}.rules`)}</p>
            </div>
            {seed === null && (
                <div className="flex flex-wrap items-center gap-3">
                    {noLevels ? null : isCoord ? (
                        <CoordOptionsPicker value={levelToOptions(level)} onChange={(o) => setLevel(optionsToLevel(o))}/>
                    ) : (
                    <label className="flex items-center gap-2 text-sm">
                        {t('trainers.level')}
                        <select value={level} onChange={(e) => setLevel(Number(e.target.value))} data-testid="trainer-level"
                                className="field px-2 py-1">
                            {id === 'board_placement' ? PLACEMENT_PUZZLES.map((p, i) => (
                                <option key={p.id} value={i + 1}>{t(`trainers.boardPuzzles.puzzles.${p.id}` as never)}</option>
                            )) : id === 'knight_tour' ? TOUR_SIZES.map((size, i) => (
                                <option key={size} value={i + 1}>{t('trainers.boardPuzzles.size', {n: size})}</option>
                            )) : Array.from({length: LEVELS}, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n}</option>)}
                        </select>
                    </label>
                    )}
                    <button type="button" onClick={start} data-testid="trainer-start"
                            className={buttonClasses('primary', 'lg')}>
                        {t(outcome ? 'trainers.again' : 'trainers.start')}
                    </button>
                </div>
            )}
            {outcome && (
                <div className="bg-black/40 rounded p-3 flex flex-wrap items-center gap-4" data-testid="trainer-result">
                    <span className="text-2xl font-bold text-amber-300">{outcome.score}</span>
                    <span className="text-sm">{t('trainers.resultLine', {seconds: Math.round(outcome.timeMs / 1000), mistakes: outcome.mistakes})}</span>
                    {outcome.record && <span className="text-emerald-300 flex items-center gap-1"><Trophy size={14}/> {t('trainers.newRecord')}</span>}
                </div>
            )}
            {seed !== null && id === 'double_strike' && <ForkGame level={level} seed={seed} onFinish={finish}/>}
            {seed !== null && id === 'tail' && <TailGame level={level} seed={seed} onFinish={finish}/>}
            {seed !== null && isCoord && <CoordinateGame trainer={id as CoordTrainer} level={level} seed={seed} onFinish={finish}/>}
            {seed !== null && id === 'memory_position' && <RestoreGame level={level} seed={seed} onFinish={finish}/>}
            {seed !== null && id === 'memory_game' && <RecallGame level={level} seed={seed} onFinish={finish}/>}
            {seed !== null && id === 'board_placement' && <PlacementGame level={level} seed={seed} onFinish={finish}/>}
            {seed !== null && id === 'knight_tour' && <KnightTourGame level={level} seed={seed} onFinish={finish}/>}
            {seed !== null && (id === 'blind_move' || id === 'blind_where') && (
                <BlindGame mode={id === 'blind_move' ? 'move' : 'where'} level={level} seed={seed} onFinish={finish}/>
            )}
            {seed !== null && id === 'calc_checks' && <ChecksGame seed={seed} onFinish={finish}/>}
            {seed !== null && id === 'structure_quiz' && <StructureQuiz seed={seed} onFinish={finish}/>}
            {seed !== null && id === 'plan_quiz' && <StructureQuiz seed={seed} onFinish={finish} variant="plan"/>}
            {seed !== null && id === 'miniatures' && <MiniatureGame seed={seed} onFinish={finish}/>}
            {seed !== null && id === 'position_plan' && <PositionPlanQuiz seed={seed} onFinish={finish}/>}
            {seed !== null && id.startsWith('calc_') && id !== 'calc_checks' && <QuizGame kind={id as QuizKind} seed={seed} onFinish={finish}/>}
            {seed !== null && (id === 'quiet_path' || id === 'knight_route') && (
                <PathGame kind={id === 'knight_route' ? 'knight' : 'quiet'} level={level} seed={seed} onFinish={finish}/>
            )}
            {history.length > 1 && (
                <section className="flex flex-col gap-1">
                    <h2 className="text-sm text-boxwood/75">{t('trainers.history')}</h2>
                    <Sparkline values={history}/>
                </section>
            )}
        </div>
    );
}
