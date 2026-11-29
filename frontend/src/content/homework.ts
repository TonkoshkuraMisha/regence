// Homework exercises of coaching clubs (task 25.3): what a coach may give. The catalogue is every exercise with an
// objective outcome (activityDone is not null) already used by the training programmes (content/programs.ts) and the
// Grand Course (content/supercourse.ts), so every item has a label, a link and a done rule, and nothing new has to be
// maintained. The kinds must match the server's club_rules.ITEM_KINDS (checked by content/__tests__/homework.test.ts).

import {COURSE} from './supercourse';
import {PROGRAMS} from './programs';
import type {Activity} from './programs';

/** The exercise kinds allowed in a homework (src/services/club_rules.py, ITEM_KINDS). */
export const HOMEWORK_KINDS = ['lesson', 'basics', 'mates', 'endgame', 'mini', 'theme', 'trainer', 'classics', 'exam'] as const;
export type HomeworkKind = typeof HOMEWORK_KINDS[number];

/** A stored homework item: {kind, id} - the server keeps no other fields. */
export interface HomeworkItem {
    kind: HomeworkKind;
    id: string;
}

const isHomework = (activity: Activity): activity is Activity & HomeworkItem =>
    (HOMEWORK_KINDS as readonly string[]).includes(activity.kind) && typeof (activity as {id?: unknown}).id === 'string';

/** The item as an Activity for activityLabel / activityLink / activityDone. */
export const asActivity = (item: HomeworkItem): Activity => ({kind: item.kind, id: item.id}) as Activity;

export const itemKey = (item: HomeworkItem) => `${item.kind}:${item.id}`;

/** Every exercise a coach may give, without repeats, in the order of the programmes and then the course. */
export function homeworkCatalog(): HomeworkItem[] {
    const seen = new Map<string, HomeworkItem>();
    const all = [...PROGRAMS.flatMap((p) => p.weeks.flat(2)), ...COURSE.flatMap((m) => m.steps)];
    for (const activity of all) {
        if (!isHomework(activity)) continue;
        const item: HomeworkItem = {kind: activity.kind, id: activity.id};
        if (!seen.has(itemKey(item))) seen.set(itemKey(item), item);
    }
    return [...seen.values()];
}
