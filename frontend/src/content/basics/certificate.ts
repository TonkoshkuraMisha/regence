// --- FILE: frontend/src/content/basics/certificate.ts ---
// The chess basics certificate (task 53.8): a player who has completed every section of the basics (BASICS in
// levels.ts; the progress record "basics-<section>", services/lessonProgress.ts) earns it. Pure rules over the
// progress rows, without network: whether it is earned, and its date - the moment the last section was first completed
// (the server keeps completed_at and never moves it), so the date stays the same whenever the certificate is opened. A
// row without the moment (a server of an older version) dates it by the fallback the caller passes (today).

import type {LessonProgress} from '../../services/lessonProgress';
import {BASICS, progressId} from './levels';
import type {SectionId} from './rules';

/** An earned certificate: its date and the sections it names, in the course's order. */
export interface BasicsCertificate {
    date: string | Date;
    sections: SectionId[];
}

/** The certificate the progress rows (by lesson id) earn, or null while a section is not completed. */
export function basicsCertificate(progress: Record<string, LessonProgress | undefined>, fallback: Date): BasicsCertificate | null {
    const rows = BASICS.map((section) => progress[progressId(section.id)]);
    if (!rows.every((row) => row?.completed)) return null;
    const moments = rows.map((row) => row?.completed_at).filter((at): at is string => typeof at === 'string');
    const date = moments.length === rows.length
        ? moments.reduce((latest, at) => (Date.parse(at) > Date.parse(latest) ? at : latest))
        : fallback;
    return {date, sections: BASICS.map((section) => section.id)};
}

/** How many sections are still to complete before the certificate. */
export function sectionsLeft(progress: Record<string, LessonProgress | undefined>): number {
    return BASICS.filter((section) => !progress[progressId(section.id)]?.completed).length;
}
