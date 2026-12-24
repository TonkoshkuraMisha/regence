// --- FILE: frontend/src/components/DesignGallery.tsx ---
// Showcase of shared design components (/design, not in the menu): the owner and developers see all components at once, on
// the same texts as in the sections, to agree on the look before porting the pages. Components are components/ui, rules are
// docs/ARCHITECTURE.md#regence-shared-design-components. Showcase labels are the design.* catalog, card examples are texts of the real sections.
// The colour glyphs (ui/glyphs) are shown as the header menu draws them: every group with its pages (nav/navGroups.ts).
// There is no server data: numbers in the examples (progress, counters) are made up for display; the position cards show two
// exercises of the endgame trainer (content/endgames.json), one from each side. Route is App.tsx.

import {useState} from 'react';
import {BookOpen, Crown, GraduationCap, Layers, Puzzle, Swords, Trophy} from 'lucide-react';
import {useI18n} from '../i18n';
import type {MessageKey} from '../i18n';
import {Badge, Button, ButtonLink, Card, CardGrid, EmptyState, Glyph, Page, PageHeader, PositionCard, ProgressBar, Section, SegmentedControl} from './ui';
import {NAV_GROUPS} from './nav/navGroups';
import endgames from '../content/endgames.json';

// The position card examples: an exercise for White and a defence for Black, each with its goal's section name.
const POSITION_EXAMPLES = ['lucena', 'philidor'].flatMap((id) => endgames.find((e) => e.id === id) ?? []);

// Tabs of the SegmentedControl example.
type Demo = 'rated' | 'themes' | 'daily';

/** Showcase page: buttons, tabs, cards, indicators and an empty state. */
export function DesignGallery() {
    const {t} = useI18n();
    const [tab, setTab] = useState<Demo>('rated');
    return (
        <Page width="default" testId="design-gallery">
            <PageHeader icon={<Layers size={24}/>} title={t('design.title')} description={t('design.intro')}
                        actions={<ButtonLink to="/learn" variant="primary" icon={<GraduationCap size={16}/>}>{t('learn.title')}</ButtonLink>}/>

            <Section title={t('design.buttons')}>
                <div className="flex flex-wrap items-center gap-2">
                    <Button variant="primary" icon={<Swords size={16}/>}>{t('design.primary')}</Button>
                    <Button>{t('design.secondary')}</Button>
                    <Button variant="ghost">{t('design.ghost')}</Button>
                    <Button variant="danger">{t('design.danger')}</Button>
                    <Button variant="primary" size="sm">{t('design.small')}</Button>
                    <Button variant="primary" size="lg">{t('design.large')}</Button>
                    <Button disabled>{t('design.disabled')}</Button>
                </div>
            </Section>

            <Section title={t('design.tabs')}>
                <SegmentedControl<Demo> label={t('design.tabs')} value={tab} onChange={setTab} testIdPrefix="design-tab" options={[
                    {id: 'rated', label: t('design.tabRated'), icon: <Puzzle size={14}/>},
                    {id: 'themes', label: t('design.tabThemes'), icon: <BookOpen size={14}/>},
                    {id: 'daily', label: t('design.tabDaily'), icon: <Crown size={14}/>},
                ]}/>
            </Section>

            <Section title={t('design.cards')}>
                <Card variant="hero" icon={<Layers size={22}/>} title={t('supercourse.title')} description={t('supercourse.card')}
                      badge={<Badge tone="accent">{t('design.current')}</Badge>}
                      footer={<><ProgressBar value={3} max={8} label={t('design.progress')}/><ButtonLink to="/learn/course" variant="primary" size="sm">{t('design.continue')}</ButtonLink></>}/>
                <CardGrid>
                    <Card to="/learn/mates" icon={<Crown size={20}/>} title={t('mateCourse.title')} description={t('mateCourse.card')}
                          badge={<Badge tone="success">{t('design.done')}</Badge>} footer={<ProgressBar value={20} max={20} label={t('design.progress')}/>}/>
                    <Card to="/learn/endgames" icon={<BookOpen size={20}/>} title={t('design.cardEndgames')} footer={<ProgressBar value={7} max={33} label={t('design.progress')}/>}/>
                    <Card variant="muted" icon={<Trophy size={20}/>} title={t('design.cardLocked')} badge={<Badge tone="danger">{t('design.locked')}</Badge>}/>
                </CardGrid>
                <h3 className="text-sm font-bold text-boxwood/80">{t('design.positionCards')}</h3>
                <CardGrid>
                    {POSITION_EXAMPLES.map((e, index) => (
                        <PositionCard key={e.id} fen={e.fen} orientation={e.side === 'black' ? 'black' : 'white'} to={`/learn/endgames/${e.id}`}
                                      title={t(`endgames.items.${e.id}` as MessageKey)} description={t(`endgames.goals.${e.goal}.section` as MessageKey)}
                                      badge={index === 0 ? <Badge tone="success">{t('learn.completed')}</Badge> : undefined}
                                      action={t(index === 0 ? 'learn.review' : 'learn.start')}/>
                    ))}
                </CardGrid>
            </Section>

            <Section title={t('design.indicators')}>
                <div className="flex flex-wrap gap-2">
                    <Badge>{t('design.neutral')}</Badge>
                    <Badge tone="accent">{t('design.current')}</Badge>
                    <Badge tone="success">{t('design.done')}</Badge>
                    <Badge tone="danger">{t('design.locked')}</Badge>
                </div>
                <div className="max-w-sm"><ProgressBar value={12} max={30} label={t('design.progress')}/></div>
            </Section>

            <Section title={t('design.glyphs')}>
                <p className="text-sm text-boxwood/80">{t('design.glyphsNote')}</p>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4" data-testid="design-glyphs">
                    {NAV_GROUPS.map((group) => (
                        <div key={group.id} className="flex flex-col gap-1.5 rounded-lg bg-black/20 p-3">
                            <h3 className="flex items-center gap-2 font-bold text-amber-200">
                                <Glyph name={group.glyph} size={32}/>{t(group.label)}
                            </h3>
                            {group.items.map((item) => (
                                <span key={`${item.to}-${item.label}`} className="flex items-center gap-2.5 font-semibold text-boxwood-light">
                                    <Glyph name={item.glyph} size={26}/>{t(item.label)}
                                </span>
                            ))}
                        </div>
                    ))}
                </div>
            </Section>

            <Section title={t('design.empty')}>
                <EmptyState icon={<Puzzle size={28}/>} title={t('design.emptyTitle')} description={t('design.emptyText')}
                            action={<ButtonLink to="/puzzles" variant="primary">{t('design.emptyAction')}</ButtonLink>}/>
            </Section>
        </Page>
    );
}
