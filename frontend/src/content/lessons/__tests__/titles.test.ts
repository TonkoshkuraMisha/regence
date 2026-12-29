// --- FILE: frontend/src/content/lessons/__tests__/titles.test.ts ---
// The light title index (content/lessons/titles.ts, task 45.21) names every lesson of the full registry exactly as the
// registry does, in both languages: the pages that switched to it show the same titles.

import {describe, expect, it} from 'vitest';

import {LESSONS} from '..';
import {LESSON_TITLES, lessonTitle} from '../titles';

describe('lesson titles', () => {
    it('has every lesson of the registry, by its id, with the same title', () => {
        expect([...LESSON_TITLES.keys()].sort()).toEqual(LESSONS.map((lesson) => lesson.id).sort());
        for (const lesson of LESSONS) {
            expect(LESSON_TITLES.get(lesson.id)).toEqual(lesson.title);
            expect(lessonTitle(lesson.id, 'uk')).toBe(lesson.title.uk ?? lesson.title.en);
            expect(lessonTitle(lesson.id, 'en')).toBe(lesson.title.en);
        }
    });

    it('knows no title for an unknown id', () => {
        expect(lessonTitle('no-such-lesson', 'en')).toBeUndefined();
    });
});
