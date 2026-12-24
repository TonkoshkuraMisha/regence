// --- FILE: frontend/src/content/courseCards.ts ---
// What a Big Course module's card shows besides its steps (task 48.31, step 6; owner decision of 24.12.2026): the
// position of the module's first step that has one, and the step its button leads to. Pure rules over the course
// content (content/supercourse.ts), without network or state; used by components/learn/SupercoursePage.tsx.
// - A position comes from a lesson's first position (lessons/format.ts lessonPreview), a basics section's first level
//   (basics/levels.ts, from White's side as the level is played) or an endgame exercise's start from the side that
//   solves it (endgames.json "side"). An exam, the library, the repertoire, a classics game (its file loads on its own
//   page), a mini-game or a trainer has none: a module of only such steps goes without a diagram. The diagram opens the
//   step whose position it is.
// - The button leads to the module's first step not done yet: Start while none is, Continue after. A topic without
//   puzzles yet is skipped, since its step opens nothing. A done module's button goes through it again from its first
//   step (Go through again).

import type {Activity} from './programs';
import type {CourseModule} from './supercourse';
import {lessonById} from './lessons';
import {lessonPreview} from './lessons/format';
import type {LessonPreview} from './lessons/format';
import {sectionById} from './basics/levels';
import endgameExercises from './endgames.json';

/** The position a card draws and the side it is seen from. */
export type CardPreview = LessonPreview;

/** Endgame exercises by id: the start position and the side the player takes. */
const ENDGAMES = new Map(endgameExercises.map((exercise) => [exercise.id, exercise]));

/** The position a step shows on a card, or undefined for a kind of step without one (see the header). */
export function stepPreview(step: Activity): CardPreview | undefined {
    switch (step.kind) {
        case 'lesson': {
            const lesson = lessonById(step.id);
            return lesson ? lessonPreview(lesson) : undefined;
        }
        case 'basics': {
            const fen = sectionById(step.id)?.levels[0]?.fen;
            return fen ? {fen, orientation: 'white'} : undefined;
        }
        case 'endgame': {
            const exercise = ENDGAMES.get(step.id);
            return exercise ? {fen: exercise.fen, orientation: exercise.side === 'black' ? 'black' : 'white'} : undefined;
        }
        default:
            return undefined;
    }
}

/** The card's position: that of the module's first step which has one, with that step (the diagram opens it). */
export function modulePreview(module: Pick<CourseModule, 'steps'>): (CardPreview & { step: Activity }) | undefined {
    for (const step of module.steps) {
        const preview = stepPreview(step);
        if (preview) return {...preview, step};
    }
    return undefined;
}

/** The label of a module's button: catalog keys shared with the School's lesson cards. */
export type NextLabel = 'learn.start' | 'learn.continue' | 'learn.review';

/**
 * Where a module's button leads (see the header). isDone says whether a step is done (auto-credit,
 * services/courseProgress.ts); isOpen false marks a step that opens nothing yet. Undefined when no step opens.
 */
export function nextModuleStep(module: Pick<CourseModule, 'steps'>, moduleDone: boolean, isDone: (step: Activity) => boolean,
                               isOpen: (step: Activity) => boolean = () => true): { step: Activity; label: NextLabel } | undefined {
    const open = module.steps.filter(isOpen);
    if (open.length === 0) return undefined;
    const next = moduleDone ? undefined : open.find((step) => !isDone(step));
    if (!next) return {step: open[0], label: 'learn.review'};
    return {step: next, label: open.some(isDone) ? 'learn.continue' : 'learn.start'};
}
