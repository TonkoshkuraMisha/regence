// --- FILE: frontend/src/components/learn/GlossaryPage.tsx ---
// The glossary of chess terms (task 53.15): /learn/glossary. The terms stand in four parts (rules, tactics, strategy,
// endgame) with links to the parts at the top, and alphabetically in the reader's language inside a part. Each term has
// its explanation and links to the lessons and basics sections that teach it. An address with #term-<id> (the lesson
// player's terms box links so) scrolls to that term and marks it. The back bar under the header leads to the school.
// Data: the rows and the terms' own texts - content/glossary.ts and glossaryTexts.json; the themes' names and explanations -
// catalogue themes.*; lesson titles - content/lessons/titles.ts; the page's own words - catalogue glossaryPage.*.

import {useEffect, useMemo} from 'react';
import {Link, useLocation} from 'react-router-dom';
import {useI18n} from '../../i18n';
import {CHESS_TERMS, TERM_GROUPS, termTexts} from '../../content/glossary';
import type {ChessTerm} from '../../content/glossary';
import {lessonTitle} from '../../content/lessons/titles';
import {Glyph, Page, PageHeader, Section} from '../ui';

/** The glossary page: the parts, and the terms of each part in alphabetical order. */
export function GlossaryPage() {
    const {t, language} = useI18n();
    // The anchors are plain ASCII ids, so the hash is compared as it is: decoding it could throw on a malformed escape.
    const target = useLocation().hash.slice(1);
    const parts = useMemo(() => {
        const collator = new Intl.Collator(language);
        return TERM_GROUPS.map((group) => ({
            group,
            terms: CHESS_TERMS.filter((term) => term.group === group)
                .map((term) => ({term, ...termTexts(term, t, language)}))
                .sort((a, b) => collator.compare(a.name, b.name)),
        }));
    }, [t, language]);

    useEffect(() => {
        if (target) document.getElementById(target)?.scrollIntoView?.({block: 'start'});
    }, [target]);

    return (
        <Page testId="glossary-page">
            <PageHeader title={t('glossaryPage.title')} icon={<Glyph name="tags" size={32}/>} description={t('glossaryPage.intro')}/>
            <nav aria-label={t('glossaryPage.parts')} className="flex flex-wrap gap-2">
                {parts.map(({group}) => (
                    <a key={group} href={`#part-${group}`} data-testid={`glossary-part-link-${group}`}
                       className="rounded border border-amber-800/60 px-2.5 py-1 text-sm text-amber-200 hover:bg-black/30">
                        {t(`glossaryPage.groups.${group}`)}
                    </a>
                ))}
            </nav>
            {parts.map(({group, terms}) => (
                <div key={group} id={`part-${group}`} className="scroll-mt-20">
                    <Section title={t(`glossaryPage.groups.${group}`)} testId={`glossary-part-${group}`}>
                        <dl className="flex flex-col gap-2">
                            {terms.map(({term, name, text}) => {
                                const marked = target === `term-${term.id}`;
                                return (
                                    <div key={term.id} id={`term-${term.id}`} data-testid={`glossary-term-${term.id}`}
                                         aria-current={marked ? 'true' : undefined}
                                         className={`scroll-mt-20 rounded-lg border p-3 flex flex-col gap-1 ${marked
                                             ? 'border-amber-400 bg-black/35' : 'border-acacia-light/40 bg-black/15'}`}>
                                        <dt className="font-bold text-amber-200">{name}</dt>
                                        <dd className="leading-relaxed text-boxwood-light/90">{text}</dd>
                                        <TermPlaces term={term}/>
                                    </div>
                                );
                            })}
                        </dl>
                    </Section>
                </div>
            ))}
        </Page>
    );
}

/** "Learn it:" and the basics sections and lessons that teach the term; nothing for a term no lesson teaches yet. */
function TermPlaces({term}: { term: ChessTerm }) {
    const {t, language} = useI18n();
    const places = [
        ...(term.basics ?? []).map((id) => ({to: `/learn/basics/${id}`, label: `${t('basics.title')}: ${t(`basics.sections.${id}.title`)}`})),
        ...(term.lessons ?? []).flatMap((id) => {
            const title = lessonTitle(id, language);
            return title !== undefined ? [{to: `/learn/${id}`, label: title}] : [];
        }),
    ];
    if (places.length === 0) return null;
    return (
        <dd className="text-sm flex flex-wrap items-baseline gap-x-3 gap-y-1" data-testid={`glossary-places-${term.id}`}>
            <span className="text-boxwood/75">{t('glossaryPage.learnIt')}</span>
            {places.map((place) => (
                <Link key={place.to} to={place.to} className="text-amber-300 hover:underline">{place.label}</Link>
            ))}
        </dd>
    );
}
