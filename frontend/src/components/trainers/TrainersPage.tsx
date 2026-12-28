// --- FILE: frontend/src/components/trainers/TrainersPage.tsx ---
// Trainers (task 19.1): /train lists all trainers with personal records; /train/:trainerId is level selection, an attempt,
// the result (score, time, mistakes, record) and a chart of the latest attempts.
// Data: services/trainers.ts (records, history and saving an attempt; server - src/api/trainers.py, table trainer_results). Games are scored on the client:
// components live in neighbouring files, pure rules and task generators in frontend/src/trainers/. Without sign-in, results are not saved.
// The list (task 48.31, step 7; owner request of 24.12.2026) is built from the shared parts (Page, PageHeader, Section,
// Card): the daily workout as the main card, the other sections (SECTIONS: programmes, exam, repertoire, the
// mating-technique trainer, Chess960, mini-games) as cards with their emblems - like the sections on the School page -
// then the drills under their own heading, in groups (trainerPreviews.ts TRAINER_GROUPS), each drill a position card:
// a position of its kind dealt afresh on each visit (TRAINER_PREVIEWS; one master game loads for the drills built from
// the games), its rules (from a tablet up, as every position card), the personal record and the "Start" label; a drill
// without a position shows its emblem. The workout card's title is a second-level heading, as the sections' titles.
// Wired up in App.tsx.
// Layout: a running game of MAIN_BOARD_TRAINERS is played on the main board, the page's way back, title, rules and
// history heading its left column (MainBoardColumn, task 48.40).

import {useEffect, useMemo, useRef, useState} from 'react';
import {Link, useParams} from 'react-router-dom';
import {ArrowLeft, Trophy} from 'lucide-react';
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
import {MainBoardColumn} from '../board/MainBoardLayout';
import {MiniatureGame} from './MiniatureGame';
import {PositionPlanQuiz} from './PositionPlanQuiz';
import type {QuizKind} from './CalcGames';
import {PLACEMENT_PUZZLES, TOUR_SIZES} from '../../trainers/boardPuzzles';
import {COORD_TRAINERS, levelToOptions, optionsToLevel} from '../../trainers/coordinates';
import type {CoordTrainer} from '../../trainers/coordinates';
import {quietFailure, showFailure} from '../../services/failures';
import {buttonClasses} from '../ui/Button';
import {Card, CardGrid, Glyph, Page, PageHeader, POSITION_CARD_EMBLEM_PX, PositionCard, Section} from '../ui';
import type {GlyphName} from '../ui/glyphs/glyphArt';
import {GuestNotice} from '../GuestNotice';
import {freshSeed, useSampleGame} from './trainerGame';
import {cardPicture, needsGame, TRAINER_GROUPS} from './trainerPreviews';
import type {ClassicGame} from '../../content/classics';

/** Number of levels in the picker (1-10); placement, knight-tour and coordinates trainers have their own list. */
const LEVELS = 10;
/**
 * Trainers whose game is played on the main board, as a game is (task 48.40): one board a game (the memory trainers show
 * the original beside it as a diagram; the coordinate and placement trainers put their own board of buttons at the main
 * board's side; the blind trainers keep the board in place, empty while the moves are read). "Light or dark" has no
 * board, so it keeps the page.
 */
const MAIN_BOARD_TRAINERS: ReadonlySet<string> = new Set(['double_strike', 'tail', 'structure_quiz', 'plan_quiz', 'miniatures',
    'position_plan', 'quiet_path', 'knight_route', 'memory_position', 'memory_game', 'coord_find', 'coord_name',
    'coord_diagonal', 'board_placement', 'knight_tour', 'blind_move', 'blind_where']);

/** Whether the trainer's running game plays on the main board: the set above and every calculation trainer. */
function playsOnMainBoard(id: string): boolean {
    return MAIN_BOARD_TRAINERS.has(id) || id.startsWith('calc_');
}

/** The training sections linked above the drills: route, test hook, the catalog section with its title and intro, emblem. */
const SECTIONS = [
    {to: '/programs', testId: 'trainer-programs', key: 'programs', glyph: 'map'},
    {to: '/exam', testId: 'trainer-exam', key: 'exam', glyph: 'exam'},
    {to: '/repertoire', testId: 'trainer-repertoire', key: 'repertoire', glyph: 'tree'},
    {to: '/play/960', testId: 'trainer-chess960', key: 'chess960', glyph: 'shuffle'},
    {to: '/train/mating', testId: 'trainer-mating', key: 'mating', glyph: 'finish'},
    {to: '/train/games', testId: 'trainer-mini-games', key: 'miniGames', glyph: 'pawns'},
] as const satisfies readonly { to: string; testId: string; key: string; glyph: GlyphName }[];

/** Personal records per trainer; a guest gets an empty object and no request is made. */
function useRecords(): Partial<Record<TrainerId, TrainerRecord>> {
    const [records, setRecords] = useState<Partial<Record<TrainerId, TrainerRecord>>>({});
    useEffect(() => {
        if (getToken()) trainersApi.records().then((r) => setRecords(r.records)).catch(quietFailure('trainer records'));
    }, []);
    return records;
}

/**
 * A drill's card: this visit's preview of its kind (or its emblem), its rules, the personal record and the "Start" label;
 * the card opens the drill's page (level choice, then the attempt).
 */
function DrillCard({id, seed, game, record}: { id: TrainerId; seed: number; game: ClassicGame | null | undefined; record?: TrainerRecord }) {
    const {t} = useI18n();
    // Only the drills built from the master games wait for the visit's game; the others are dealt once.
    const sample = needsGame(id) ? game : null;
    const picture = useMemo(() => cardPicture(id, seed, sample), [id, seed, sample]);
    // A pending picture leaves the diagram's place empty until the game arrives (no emblem flashing first).
    const media = picture.kind === 'diagram'
        ? {fen: picture.preview.fen, orientation: picture.preview.orientation, marks: picture.preview.marks}
        : {emblem: picture.kind === 'emblem' ? <Glyph name={picture.emblem} size={POSITION_CARD_EMBLEM_PX}/> : undefined};
    return (
        <PositionCard {...media} to={`/train/${id}`} testId={`trainer-${id}`} title={t(`trainers.${id}.title`)} headingLevel={4}
                      description={t(`trainers.${id}.rules`)} action={t('trainers.start')}
                      caption={record && (
                          <span className="inline-flex items-center gap-1 text-amber-300">
                              <Trophy size={12}/> {t('trainers.recordLine', {best: record.best, level: record.max_level})}
                          </span>
                      )}/>
    );
}

/** List of all trainers: the workout, the other sections, and the drills by group, each a position card with its record. */
export function TrainersPage() {
    const {t} = useI18n();
    const records = useRecords();
    const [seed] = useState(freshSeed);
    const game = useSampleGame(seed);
    return (
        <Page testId="trainers-page">
            <PageHeader title={t('trainers.title')} icon={<Glyph name="stairs" size={32}/>}/>
            {!getToken() && <GuestNotice text="trainers.loginToSave" compact/>}
            <Card variant="hero" to="/workout" testId="trainer-workout" icon={<Glyph name="calendar" size={32}/>} headingLevel={2}
                  title={t('workout.title')} description={t('workout.intro')}/>
            <Section title={t('trainers.sectionsHeading')} testId="trainers-sections">
                {/* Two to a row from a phone up (visual step 19): on a phone each is its title and the start of its
                    description, so the drills below are not pushed several screens down. */}
                <div className="grid grid-cols-2 lg:grid-cols-3 gap-3">
                    {SECTIONS.map((section) => (
                        <Card key={section.to} to={section.to} testId={section.testId} icon={<Glyph name={section.glyph} size={28}/>}
                              title={t(`${section.key}.title`)} description={t(`${section.key}.intro`)} compactOnPhone/>
                    ))}
                </div>
            </Section>
            <Section title={t('trainers.drillsHeading')} testId="trainers-drills">
                <p className="text-sm text-boxwood/80">{t('trainers.intro')}</p>
                {TRAINER_GROUPS.map((group) => (
                    <div key={group.id} className="flex flex-col gap-2" data-testid={`trainers-group-${group.id}`}>
                        <h3 className="font-bold text-amber-300">{t(`trainers.groups.${group.id}`)}</h3>
                        {/* Two to a row: a drill's rules are longer than a lesson's summary, and groups of four and six fill
                            their rows. */}
                        <CardGrid cols={2}>
                            {group.trainers.map((id) => <DrillCard key={id} id={id} seed={seed} game={game} record={records[id]}/>)}
                        </CardGrid>
                    </div>
                ))}
            </Section>
        </Page>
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
        setSeed(freshSeed());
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

    const game = seed === null ? null : (
        <>
            {id === 'double_strike' && <ForkGame level={level} seed={seed} onFinish={finish}/>}
            {id === 'tail' && <TailGame level={level} seed={seed} onFinish={finish}/>}
            {isCoord && <CoordinateGame trainer={id as CoordTrainer} level={level} seed={seed} onFinish={finish}/>}
            {id === 'memory_position' && <RestoreGame level={level} seed={seed} onFinish={finish}/>}
            {id === 'memory_game' && <RecallGame level={level} seed={seed} onFinish={finish}/>}
            {id === 'board_placement' && <PlacementGame level={level} seed={seed} onFinish={finish}/>}
            {id === 'knight_tour' && <KnightTourGame level={level} seed={seed} onFinish={finish}/>}
            {(id === 'blind_move' || id === 'blind_where') && (
                <BlindGame mode={id === 'blind_move' ? 'move' : 'where'} level={level} seed={seed} onFinish={finish}/>
            )}
            {id === 'calc_checks' && <ChecksGame seed={seed} onFinish={finish}/>}
            {id === 'structure_quiz' && <StructureQuiz seed={seed} onFinish={finish}/>}
            {id === 'plan_quiz' && <StructureQuiz seed={seed} onFinish={finish} variant="plan"/>}
            {id === 'miniatures' && <MiniatureGame seed={seed} onFinish={finish}/>}
            {id === 'position_plan' && <PositionPlanQuiz seed={seed} onFinish={finish}/>}
            {id.startsWith('calc_') && id !== 'calc_checks' && <QuizGame kind={id as QuizKind} seed={seed} onFinish={finish}/>}
            {(id === 'quiet_path' || id === 'knight_route') && (
                <PathGame kind={id === 'knight_route' ? 'knight' : 'quiet'} level={level} seed={seed} onFinish={finish}/>
            )}
        </>
    );

    // A running game with a board is played on the main board (task 48.40): the trainer's way back, title, rules and
    // history head the shell's left column, the game adds its own part.
    if (game && playsOnMainBoard(id)) {
        return (
            <div className="contents" data-testid="trainer-page">
                <MainBoardColumn content={(
                    <div className="flex flex-col gap-3 text-boxwood-light">
                    <Link to="/train" className="text-sm text-amber-400 hover:underline flex items-center gap-1"><ArrowLeft size={14}/> {t('trainers.title')}</Link>
                    <div>
                        <h1 className="text-2xl font-bold text-amber-200">{t(`trainers.${id}.title`)}</h1>
                        <p className="text-boxwood/85">{t(`trainers.${id}.rules`)}</p>
                    </div>
                    {history.length > 1 && (
                        <section className="flex flex-col gap-1">
                            <h2 className="text-sm text-boxwood/75">{t('trainers.history')}</h2>
                            <Sparkline values={history}/>
                        </section>
                    )}
                    </div>
                )}>
                    {game}
                </MainBoardColumn>
            </div>
        );
    }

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
            {game}
            {history.length > 1 && (
                <section className="flex flex-col gap-1">
                    <h2 className="text-sm text-boxwood/75">{t('trainers.history')}</h2>
                    <Sparkline values={history}/>
                </section>
            )}
        </div>
    );
}
