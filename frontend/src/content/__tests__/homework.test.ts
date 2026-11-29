// The homework catalogue of coaching clubs (task 25.3, content/homework.ts): it is not empty, it has no repeats, every
// item is of an allowed kind and has a done rule, so the coach's progress table can mark it.

import {describe, expect, it} from 'vitest';
import {HOMEWORK_KINDS, asActivity, homeworkCatalog, itemKey} from '../homework';
import {activityDone} from '../../services/courseProgress';

const NO_FACTS = {lessons: [], themes: [], trainers: [], exams: {}};

describe('homeworkCatalog', () => {
    const catalog = homeworkCatalog();

    it('offers exercises of every allowed kind without repeats', () => {
        expect(new Set(catalog.map(itemKey)).size).toBe(catalog.length);
        for (const kind of HOMEWORK_KINDS) expect(catalog.some((item) => item.kind === kind)).toBe(true);
    });

    it('only holds exercises with a done rule', () => {
        for (const item of catalog) expect(activityDone(asActivity(item), NO_FACTS)).not.toBeNull();
    });
});
