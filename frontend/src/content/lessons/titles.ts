// --- FILE: frontend/src/content/lessons/titles.ts ---
// Lesson titles by lesson id, without the lessons themselves (task 45.21). Pages that only name a lesson - an attachment
// in a message or the feed, the glossary, a coach's programme - used content/lessons (lessonById), which pulls every
// lesson's steps into their chunk (205 KB gzip). Here each lesson JSON gives only its `title` (Vite's JSON named export),
// so the rest of the file stays out of the bundle these pages load (measured: 3 KB gzip against 204 KB). A lesson's id is its file name (checked by
// content/lessons/__tests__/titles.test.ts against the full registry).

import type {Language} from '../../i18n';
import type {LocalizedText} from './format';

// The query makes each file a module of its own, apart from the one the full registry imports: shared, it would sit in
// the registry's chunk whole, and this index would import that chunk.
const titleModules = import.meta.glob<LocalizedText>(['./*.json', '!./courses.json'],
    {eager: true, import: 'title', query: '?title'});

/** {lesson id: its title in both languages}: the id is the JSON file's name without the extension. */
export const LESSON_TITLES: ReadonlyMap<string, LocalizedText> = new Map(
    Object.entries(titleModules).map(([path, title]) => [path.slice(2, -'.json'.length), title]));

/** The lesson's title in the language (English when the language has none); undefined for an unknown id. */
export function lessonTitle(id: string, language: Language): string | undefined {
    const title = LESSON_TITLES.get(id);
    return title ? title[language] ?? title.en : undefined;
}
