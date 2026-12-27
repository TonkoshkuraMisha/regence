// --- FILE: frontend/src/components/trainers/trainerPreviews.ts ---
// The drills of the trainers list as position cards (task 48.31, step 7; owner request of 24.12.2026, docs/owner-decisions
// section 24): the groups the list shows them in (TRAINER_GROUPS) and each drill's preview (TRAINER_PREVIEWS) - a position
// of its own kind, dealt afresh on each visit of the list ("a position generated each time gets a generated preview").
// - generated: the drill's own generator at PREVIEW_LEVEL (frontend/src/trainers/), with the marks its board shows - the
//   star of a path's target, the highlighted knight or head, the square a quiz asks about (CalcGames' makeQuiz), the dot
//   on the square a coordinate drill asks about (without the coordinate labels its first levels print on the board);
// - classic: the same generators over one master game of the collection, loaded on demand (content/classics: one file of
//   about 13 kB, not the whole collection), for the drills that take their positions from the games - memory of a game,
//   blindfold play, checks, exchanges, evaluation and the choice between two moves;
// - emblem: no board to show - the colour of a square is asked without one, the placement puzzles and the knight's tour
//   start on small boards, and the structure, plan and miniature quizzes take their positions from a library query
//   (ORDER BY random() over the whole game library, too heavy to run for a picture on every visit of the list).
// A generator that finds nothing, or a game that does not load, leaves the drill's emblem, so a card is never broken.

import endgames from '../../content/endgames.json';
import type {ClassicGame} from '../../content/classics';
import {boardFen, newGame} from '../../trainers/tail';
import {forkLevel, pathLevel} from '../../trainers/vision';
import {pickGame, pickPosition, positionPool, recallPlies} from '../../trainers/memory';
import {blindTask} from '../../trainers/blindPuzzles';
import {checksPosition} from '../../trainers/calculation';
import {coordQuestion, levelToOptions} from '../../trainers/coordinates';
import {planAttempt} from '../../trainers/positionPlans';
import type {TrainerId} from '../../services/trainers';
import type {DiagramMarks, DiagramOrientation} from '../ui';
import type {GlyphName} from '../ui/glyphs/glyphArt';
import {quietFailure} from '../../services/failures';
import {makeQuiz} from './CalcGames';
import type {QuizKind} from './CalcGames';

/** The level a preview is dealt at: the first one, what a newcomer meets first. */
export const PREVIEW_LEVEL = 1;

/** The board of the coordinates drills: no pieces at all. */
const EMPTY_BOARD = '8/8/8/8/8/8/8/8 w - - 0 1';

/** A drill's preview: the position, the side at the bottom (as the drill's own board shows it) and its marks. */
export interface TrainerPreview {
    fen: string;
    orientation: DiagramOrientation;
    marks?: DiagramMarks;
}

/** Where a drill's preview comes from (see the file header); every rule names the emblem shown without a position. */
type PreviewRule =
    | { kind: 'generated'; make: (seed: number) => TrainerPreview | null; emblem: GlyphName }
    | { kind: 'classic'; make: (game: ClassicGame, seed: number) => TrainerPreview | null; emblem: GlyphName }
    | { kind: 'emblem'; emblem: GlyphName };

/** A game's positions, replayed once per game for all its drills. */
const replayed = new WeakMap<ClassicGame, string[]>();

/** The positions of a game after each of its plies (positionPool keeps them in order). */
function gamePositions(game: ClassicGame): string[] {
    let positions = replayed.get(game);
    if (!positions) {
        positions = positionPool([game], []);
        replayed.set(game, positions);
    }
    return positions;
}

/** A calculation quiz's first question as a preview, with the square it asks about highlighted. */
function quizPreview(kind: QuizKind, games: ClassicGame[], seed: number, marks: DiagramMarks = {}): TrainerPreview | null {
    const quiz = makeQuiz(kind, games, games.length ? gamePositions(games[0]) : [], seed, 0);
    return quiz && {fen: quiz.fen, orientation: quiz.orientation, marks: {highlights: quiz.highlights, ...marks}};
}

/** The coordinates drills' empty board, from the side level 1 shows it, with the square a question marks. */
function coordPreview(trainer: 'coord_find' | 'coord_name' | 'coord_diagonal', seed: number): TrainerPreview {
    // "Find the square" names its square in words: its board has no mark (CoordinateGames.tsx).
    const marked = trainer === 'coord_find' ? [] : [coordQuestion(trainer, seed, 0).square];
    return {fen: EMPTY_BOARD, orientation: levelToOptions(PREVIEW_LEVEL).side, marks: {kingless: true, dots: marked}};
}

/** Every drill's preview rule; the boards and marks follow the drill's own game component (VisionGames.tsx and so on). */
export const TRAINER_PREVIEWS: Record<TrainerId, PreviewRule> = {
    quiet_path: {kind: 'generated', emblem: 'knight', make: (seed) => {
        const level = pathLevel('quiet', PREVIEW_LEVEL, seed);
        return {fen: level.fen, orientation: 'white', marks: {stars: [level.target]}};
    }},
    knight_route: {kind: 'generated', emblem: 'knight', make: (seed) => {
        const level = pathLevel('knight', PREVIEW_LEVEL, seed);
        return {fen: level.fen, orientation: 'white', marks: {stars: [level.target]}};
    }},
    double_strike: {kind: 'generated', emblem: 'knight', make: (seed) => {
        const level = forkLevel(PREVIEW_LEVEL, seed);
        return {fen: level.fen, orientation: 'white', marks: {highlights: [level.knight]}};
    }},
    tail: {kind: 'generated', emblem: 'knight', make: (seed) => {
        const state = newGame(PREVIEW_LEVEL, seed);
        return {fen: boardFen(state), orientation: 'white', marks: {kingless: true, highlights: [state.head]}};
    }},
    board_placement: {kind: 'emblem', emblem: 'block'},
    knight_tour: {kind: 'emblem', emblem: 'knight'},
    coord_find: {kind: 'generated', emblem: 'compass', make: (seed) => coordPreview('coord_find', seed)},
    coord_name: {kind: 'generated', emblem: 'compass', make: (seed) => coordPreview('coord_name', seed)},
    coord_color: {kind: 'emblem', emblem: 'compass'},
    coord_diagonal: {kind: 'generated', emblem: 'compass', make: (seed) => coordPreview('coord_diagonal', seed)},
    // Level 1 asks for few pieces, so its positions come from the endgame exercises, which are part of the drill's pool.
    memory_position: {kind: 'generated', emblem: 'thought', make: (seed) => {
        const fen = pickPosition(positionPool([], endgames as { fen: string }[]), PREVIEW_LEVEL, seed);
        return fen ? {fen, orientation: 'white'} : null;
    }},
    // The position the shown moves lead to: the one the player then reaches again on the board.
    memory_game: {kind: 'classic', emblem: 'thought', make: (game, seed) => {
        const picked = pickGame([game], PREVIEW_LEVEL, seed);
        const fen = picked ? gamePositions(picked)[recallPlies(PREVIEW_LEVEL) - 1] : undefined;
        return fen ? {fen, orientation: 'white'} : null;
    }},
    blind_move: {kind: 'classic', emblem: 'thought', make: (game, seed) => {
        const task = blindTask([game], PREVIEW_LEVEL, seed, 0);
        return task && {fen: task.startFen, orientation: task.side};
    }},
    blind_where: {kind: 'classic', emblem: 'thought', make: (game, seed) => {
        const task = blindTask([game], PREVIEW_LEVEL, seed, 0);
        return task && {fen: task.startFen, orientation: task.side};
    }},
    calc_checks: {kind: 'classic', emblem: 'gauge', make: (game, seed) => {
        const fen = checksPosition(gamePositions(game), seed);
        return fen ? {fen, orientation: 'white'} : null;
    }},
    calc_exchange: {kind: 'classic', emblem: 'gauge', make: (game, seed) => quizPreview('calc_exchange', [game], seed)},
    calc_distance: {kind: 'generated', emblem: 'gauge', make: (seed) => quizPreview('calc_distance', [], seed, {kingless: true})},
    calc_square: {kind: 'generated', emblem: 'gauge', make: (seed) => quizPreview('calc_square', [], seed)},
    miniatures: {kind: 'emblem', emblem: 'mate'},
    calc_eval: {kind: 'classic', emblem: 'magnifier', make: (game, seed) => quizPreview('calc_eval', [game], seed)},
    calc_compare: {kind: 'classic', emblem: 'magnifier', make: (game, seed) => quizPreview('calc_compare', [game], seed)},
    structure_quiz: {kind: 'emblem', emblem: 'pawns'},
    plan_quiz: {kind: 'emblem', emblem: 'map'},
    position_plan: {kind: 'generated', emblem: 'map', make: (seed) => {
        const shown = planAttempt(seed, 1)[0];
        return shown ? {fen: shown.question.fen, orientation: shown.question.fen.split(' ')[1] === 'b' ? 'black' : 'white'} : null;
    }},
};

/** The drills' groups on the trainers list, in order; every drill is in exactly one (trainerPreviews.test.ts). */
export const TRAINER_GROUPS = [
    {id: 'pieces', trainers: ['quiet_path', 'knight_route', 'double_strike', 'tail', 'board_placement', 'knight_tour']},
    {id: 'coordinates', trainers: ['coord_find', 'coord_name', 'coord_color', 'coord_diagonal']},
    {id: 'memory', trainers: ['memory_position', 'memory_game', 'blind_move', 'blind_where']},
    {id: 'calculation', trainers: ['calc_checks', 'calc_exchange', 'calc_distance', 'calc_square', 'miniatures']},
    {id: 'understanding', trainers: ['calc_eval', 'calc_compare', 'structure_quiz', 'plan_quiz', 'position_plan']},
] as const satisfies readonly { id: string; trainers: readonly TrainerId[] }[];

export type TrainerGroupId = typeof TRAINER_GROUPS[number]['id'];

/** What a drill's card shows in the diagram's place: the preview, the drill's emblem, or nothing while its game loads. */
export type CardPicture =
    | { kind: 'diagram'; preview: TrainerPreview }
    | { kind: 'emblem'; emblem: GlyphName }
    | { kind: 'pending' };

/** Whether a drill's preview waits for the master game of the visit. */
export function needsGame(id: TrainerId): boolean {
    return TRAINER_PREVIEWS[id].kind === 'classic';
}

/**
 * The picture of a drill's card for this visit's seed. game: the visit's master game - undefined while it loads, null if
 * it did not load. A generator that throws (it found no position) gives the emblem, like one that returns null.
 */
export function cardPicture(id: TrainerId, seed: number, game: ClassicGame | null | undefined): CardPicture {
    const rule = TRAINER_PREVIEWS[id];
    if (rule.kind === 'emblem') return {kind: 'emblem', emblem: rule.emblem};
    if (rule.kind === 'classic' && game === undefined) return {kind: 'pending'};
    let preview: TrainerPreview | null = null;
    try {
        if (rule.kind === 'generated') preview = rule.make(seed);
        else if (game) preview = rule.make(game, seed);
    } catch (err) {
        quietFailure(`trainer preview ${id}`)(err);
    }
    return preview ? {kind: 'diagram', preview} : {kind: 'emblem', emblem: rule.emblem};
}
