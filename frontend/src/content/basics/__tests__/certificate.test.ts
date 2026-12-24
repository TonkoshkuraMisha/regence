// The chess basics certificate (task 53.8): earned once every section is completed, dated by the last completion.

import {describe, expect, it} from 'vitest';
import {basicsCertificate, sectionsLeft} from '../certificate';
import {BASICS, progressId} from '../levels';
import type {LessonProgress} from '../../../services/lessonProgress';

const TODAY = new Date('2026-12-24T12:00:00Z');

/** Every section completed, the n-th on the n-th day of December unless a time is given. */
function allDone(times: (string | null | undefined)[] = BASICS.map((_, i) => `2026-12-${String(i + 1).padStart(2, '0')}T10:00:00Z`)) {
    return Object.fromEntries(BASICS.map((section, i): [string, LessonProgress] => [progressId(section.id), {
        lesson_id: progressId(section.id), step: section.levels.length - 1, steps_total: section.levels.length, completed: true,
        exam_score: null, exam_total: null, completed_at: times[i]}]));
}

describe('the chess basics certificate', () => {
    it('is earned once every section is completed, and names them in the course order', () => {
        expect(basicsCertificate(allDone(), TODAY)?.sections).toEqual(BASICS.map((section) => section.id));
    });

    it('is dated by the section completed last, wherever it stands in the course', () => {
        const times = BASICS.map((_, i) => `2026-12-0${(i % 3) + 1}T10:00:00Z`);
        times[2] = '2026-12-20T09:30:00Z';
        expect(basicsCertificate(allDone(times), TODAY)?.date).toBe('2026-12-20T09:30:00Z');
    });

    it('is dated today when a row carries no completion time (a server of an older version)', () => {
        const times: (string | null | undefined)[] = BASICS.map(() => '2026-12-01T10:00:00Z');
        times[5] = undefined;
        expect(basicsCertificate(allDone(times), TODAY)?.date).toBe(TODAY);
        times[5] = null;
        expect(basicsCertificate(allDone(times), TODAY)?.date).toBe(TODAY);
    });

    it('is not earned while a section is only started or missing', () => {
        const progress = allDone();
        const last = progressId(BASICS[BASICS.length - 1].id);
        progress[last] = {...progress[last], completed: false, completed_at: null};
        expect(basicsCertificate(progress, TODAY)).toBeNull();
        expect(sectionsLeft(progress)).toBe(1);
        delete progress[progressId(BASICS[0].id)];
        expect(basicsCertificate(progress, TODAY)).toBeNull();
        expect(sectionsLeft(progress)).toBe(2);
        expect(sectionsLeft({})).toBe(BASICS.length);
    });
});
