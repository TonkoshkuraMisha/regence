// The Big Course module cards (task 48.31, step 6): which position a module's card draws and where its button leads
// (content/courseCards.ts), checked over the real course content.

import {describe, expect, it} from 'vitest';
import {modulePreview, nextModuleStep, stepPreview} from '../courseCards';
import type {Activity} from '../programs';
import {COURSE, moduleStatus} from '../supercourse';
import {lessonById} from '../lessons';
import {lessonPreview} from '../lessons/format';
import {sectionById} from '../basics/levels';
import endgames from '../endgames.json';

const lesson = (id: string): Activity => ({kind: 'lesson', id});
const theme = (id: string): Activity => ({kind: 'theme', id});
const endgame = (id: string): Activity => ({kind: 'endgame', id});

describe('the position of a step', () => {
    it("a lesson shows its first position, from the side its author set", () => {
        expect(stepPreview(lesson('tactics-double-attack'))).toEqual(lessonPreview(lessonById('tactics-double-attack')!));
    });

    it("a basics section shows its first level from White's side, as the level is played", () => {
        expect(stepPreview({kind: 'basics', id: 'knight'})).toEqual({fen: sectionById('knight')!.levels[0].fen, orientation: 'white'});
    });

    it('an endgame exercise shows its start from the side that solves it', () => {
        const black = endgames.find((exercise) => exercise.side === 'black')!;
        const white = endgames.find((exercise) => exercise.side === 'white')!;
        expect(stepPreview(endgame(black.id))).toEqual({fen: black.fen, orientation: 'black'});
        expect(stepPreview(endgame(white.id))).toEqual({fen: white.fen, orientation: 'white'});
    });

    it('an exam, the library, the repertoire, a classics game and an unknown id have none', () => {
        for (const step of [{kind: 'exam', id: 'level1'}, {kind: 'library'}, {kind: 'repertoire'}, {kind: 'classics', id: 'kasparov-timman-1995'},
            theme('fork'), lesson('no-such-lesson'), endgame('no-such-exercise'), {kind: 'basics', id: 'no-such-section'}] as Activity[]) {
            expect(stepPreview(step)).toBeUndefined();
        }
    });
});

describe("a module card's diagram", () => {
    it('is the position of the first step that has one, and opens that step', () => {
        const steps = [theme('fork'), lesson('tactics-pin'), lesson('tactics-double-attack')];
        expect(modulePreview({steps})).toEqual({...lessonPreview(lessonById('tactics-pin')!)!, step: steps[1]});
    });

    it('is missing for a module of steps without a position', () => {
        expect(modulePreview({steps: [{kind: 'exam', id: 'level1'}, {kind: 'repertoire'}]})).toBeUndefined();
    });

    it('is drawn for every ready module that holds a lesson, a basics section or an endgame exercise', () => {
        const positioned = new Set(['lesson', 'basics', 'endgame']);
        const ready = COURSE.filter((module) => moduleStatus(module) === 'ready');
        const expected = ready.filter((module) => module.steps.some((step) => positioned.has(step.kind)));
        expect(expected.length).toBeGreaterThan(100);
        expect(expected.filter((module) => !modulePreview(module)).map((module) => module.code)).toEqual([]);
    });
});

describe("a module's button", () => {
    const steps = [lesson('a'), theme('b'), theme('c')];
    const doneOf = (...ids: string[]) => (step: Activity) => 'id' in step && ids.includes(step.id as string);

    it('starts at the first step while none is done', () => {
        expect(nextModuleStep({steps}, false, doneOf())).toEqual({step: steps[0], label: 'learn.start'});
    });

    it('continues at the first step not done yet, wherever it is', () => {
        expect(nextModuleStep({steps}, false, doneOf('a'))).toEqual({step: steps[1], label: 'learn.continue'});
        expect(nextModuleStep({steps}, false, doneOf('b'))).toEqual({step: steps[0], label: 'learn.continue'});
    });

    it('goes through a done module again from its first step', () => {
        expect(nextModuleStep({steps}, true, doneOf('a'))).toEqual({step: steps[0], label: 'learn.review'});
    });

    it('goes through again when every step that opens is done, though the module is not', () => {
        expect(nextModuleStep({steps}, false, doneOf('a', 'b'), (step) => step !== steps[2])).toEqual({step: steps[0], label: 'learn.review'});
    });

    it('skips a step that opens nothing yet, and is missing when no step opens', () => {
        expect(nextModuleStep({steps}, false, doneOf('a'), (step) => step !== steps[1])).toEqual({step: steps[2], label: 'learn.continue'});
        expect(nextModuleStep({steps}, false, doneOf(), (step) => step !== steps[0])).toEqual({step: steps[1], label: 'learn.start'});
        expect(nextModuleStep({steps}, false, doneOf(), () => false)).toBeUndefined();
    });
});
