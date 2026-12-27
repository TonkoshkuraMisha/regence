// --- FILE: frontend/src/components/learn/LessonTerms.tsx ---
// "Terms of this lesson" under a lesson's step (task 53.15): each term the lesson teaches (content/glossary.ts) opens in
// place with its explanation and a link to it in the glossary (/learn/glossary#term-<id>), so a word can be looked up
// without leaving the lesson. Nothing is drawn for a lesson no glossary term names. Texts - content/glossary.ts (termTexts)
// and catalogue glossaryPage.*.

import {Link} from 'react-router-dom';
import {useI18n} from '../../i18n';
import {termsOfLesson, termTexts} from '../../content/glossary';

/** The lesson's glossary terms, each a disclosure with its explanation. */
export function LessonTerms({lessonId}: { lessonId: string }) {
    const {t, language} = useI18n();
    const terms = termsOfLesson(lessonId);
    if (terms.length === 0) return null;
    return (
        <div className="border-t border-acacia-light/40 pt-2 text-sm flex flex-col gap-1" data-testid="lesson-terms">
            <span className="text-boxwood/75">{t('glossaryPage.inLesson')}</span>
            {terms.map((term) => {
                const {name, text} = termTexts(term, t, language);
                return (
                    <details key={term.id} data-testid={`lesson-term-${term.id}`} className="rounded bg-black/20 px-2 py-1">
                        <summary className="cursor-pointer text-amber-200">{name}</summary>
                        <p className="mt-1 leading-relaxed">{text}</p>
                        <Link to={`/learn/glossary#term-${term.id}`} className="text-amber-300 hover:underline">
                            {t('glossaryPage.inGlossary')}
                        </Link>
                    </details>
                );
            })}
        </div>
    );
}
