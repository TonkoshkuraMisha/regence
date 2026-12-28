// --- FILE: frontend/src/components/learn/LearnPage.tsx ---
// School (task 14.1): /learn has courses and lessons with the player's progress; /learn/:lessonId is a lesson in the player.
// Progress is stored on the server only for signed-in users; without sign-in a lesson can be completed but is not remembered.
// Layout (owner's plan 18.11, shared components): the "Great Course" is the main card (its title a second-level heading,
// right under the page title), courses and trainers are
// a grid of cards (SCHOOL_CARDS, each with the colour glyph of its menu item; the endgame trainer's states its number of
// exercises, counted from content/endgames.json, and the master games' the number of games, CLASSIC_IDS). Lessons are by course: a course is a subsection with a "completed N of
// M" bar for signed-in users (the number of lessons for a guest), and every lesson is a position card (task 48.31, owner
// request of 24.12): the lesson's first position from the side its board shows (lessonPreview), its summary, the exam
// result, "Completed" and a labelled action - Start, Continue or Go through again.
// Data: courses and lessons are content/lessons (COURSES, lessonById, lessonsOfCourse, nextLesson); progress is services/lessonProgress.ts. Wired in App.tsx.

import {useEffect, useRef, useState} from 'react';
import {Link, useParams} from 'react-router-dom';
import {Check} from 'lucide-react';
import type {MessageKey, MessagePluralKey} from '../../i18n';
import {Badge, Card, CardGrid, Glyph, Page, PageHeader, PositionCard, ProgressBar, Section} from '../ui';
import type {GlyphName} from '../ui';
import {useI18n} from '../../i18n';
import {COURSES, lessonById, lessonsOfCourse, localized, nextLesson} from '../../content/lessons';
import {lessonPreview} from '../../content/lessons/format';
import type {CourseInfo, Lesson} from '../../content/lessons/format';
import endgameExercises from '../../content/endgames.json';
import {CLASSIC_IDS} from '../../content/classics';
import {fetchLessonProgress, saveLessonProgress} from '../../services/lessonProgress';
import type {LessonProgress} from '../../services/lessonProgress';
import {LessonPlayer} from './LessonPlayer';
import {getToken} from '../../services/authToken';
import {ReservedSlot} from '../ReservedSlot';
import {showFailure} from '../../services/failures';
import {buttonClasses} from '../ui/Button';
import {GuestNotice} from '../GuestNotice';

/** Lesson progress of a signed-in user by lesson_id and a "loaded" flag; a guest has no request, loaded is true at once. */
function useProgress(): [Record<string, LessonProgress>, boolean] {
    const [progress, setProgress] = useState<Record<string, LessonProgress>>({});
    const [loaded, setLoaded] = useState(false);
    useEffect(() => {
        const token = getToken();
        if (!token) {
            setLoaded(true);
            return;
        }
        let alive = true;
        fetchLessonProgress(token)
            .then((items) => alive && setProgress(Object.fromEntries(items.map((p) => [p.lesson_id, p]))))
            .catch(showFailure('learn.progressNotLoaded'))
            .finally(() => alive && setLoaded(true));
        return () => {
            alive = false;
        };
    }, []);
    return [progress, loaded];
}

/** A school card's description: a fixed text, or a text with a number counted from the section's data (plural forms). */
type CardText = { text: MessageKey } | { countText: MessagePluralKey; count: number };

/** School courses and trainers: address, heading, description and card glyph (the same as in the header menu). A new section is a row here. */
const SCHOOL_CARDS: ({ id: string; to: string; title: MessageKey; glyph: GlyphName } & CardText)[] = [
    {id: 'basics', to: '/learn/basics', title: 'basics.title', text: 'basics.card', glyph: 'block'},
    {id: 'mates', to: '/learn/mates', title: 'mateCourse.title', text: 'mateCourse.card', glyph: 'mate'},
    // Every exercise of the catalogue is on the trainer's page once (task 48.31, step 1), so its length is the number shown.
    {id: 'endgames', to: '/learn/endgames', title: 'endgames.title', countText: 'endgames.card', count: endgameExercises.length, glyph: 'finish'},
    // The collection's files are known without loading them (CLASSIC_IDS), so the card's number follows the collection.
    {id: 'classics', to: '/learn/classics', title: 'classics.title', countText: 'classics.card', count: CLASSIC_IDS.length, glyph: 'scroll'},
    {id: 'guess', to: '/guess', title: 'guess.title', text: 'guess.fromLearn', glyph: 'thought'},
    {id: 'explorer', to: '/tools', title: 'explorer.title', text: 'explorer.card', glyph: 'compass'},
    {id: 'glossary', to: '/learn/glossary', title: 'glossaryPage.title', text: 'glossaryPage.card', glyph: 'tags'},
];

/** One lesson as a position card: its first position, the exam result as the caption, "Completed" and the action's label. */
function LessonCard({lesson, progress}: { lesson: Lesson; progress: LessonProgress | undefined }) {
    const {t, language} = useI18n();
    const preview = lessonPreview(lesson);
    const to = `/learn/${lesson.id}`;
    const testId = `learn-lesson-${lesson.id}`;
    const title = localized(lesson.title, language);
    const summary = localized(lesson.summary, language);
    const action = progress?.completed ? t('learn.review') : progress ? t('learn.continue') : t('learn.start');
    const badge = progress?.completed ? <Badge tone="success" icon={<Check size={12}/>}>{t('learn.completed')}</Badge> : undefined;
    const exam = progress?.exam_total != null && progress.exam_score != null
        ? t('learn.examScore', {score: progress.exam_score, total: progress.exam_total}) : undefined;
    if (!preview) {
        // No shipped lesson lacks a position (validateLesson); a malformed one stays reachable, as a card without a diagram.
        return <Card to={to} testId={testId} title={title} description={summary} badge={badge} headingLevel={4}/>;
    }
    return (
        <PositionCard fen={preview.fen} orientation={preview.orientation} to={to} testId={testId} title={title}
                      caption={exam} description={summary} badge={badge} action={action} headingLevel={4}/>
    );
}

/** A course: its heading with the bar of completed lessons (signed in) or their number (a guest), its summary, the lesson cards. */
function CourseGroup({course, progress, signedIn}: { course: CourseInfo; progress: Record<string, LessonProgress>; signedIn: boolean }) {
    const {t, tp, language} = useI18n();
    const lessons = lessonsOfCourse(course.id);
    const done = lessons.filter((lesson) => progress[lesson.id]?.completed).length;
    return (
        <div className="flex flex-col gap-2" data-testid={`learn-course-${course.id}`}>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                <h3 className="font-bold text-amber-300">{localized(course.title, language)}</h3>
                {signedIn
                    ? <div className="w-40"><ProgressBar value={done} max={lessons.length} label={t('learn.lessonsDone')}/></div>
                    : <span className="text-xs text-boxwood/70">{tp('learn.lessonsCount', lessons.length)}</span>}
            </div>
            <p className="text-sm text-boxwood/80">{localized(course.summary, language)}</p>
            <CardGrid>
                {lessons.map((lesson) => <LessonCard key={lesson.id} lesson={lesson} progress={progress[lesson.id]}/>)}
            </CardGrid>
        </div>
    );
}

/** School home: the great course card, section cards and lessons by course, each lesson a position card. */
export function LearnPage() {
    const {t, tp} = useI18n();
    const [progress] = useProgress();
    const signedIn = Boolean(getToken());
    return (
        <Page testId="learn-page">
            <PageHeader title={t('learn.title')} icon={<Glyph name="chalkboard" size={32}/>} description={t('learn.intro')}/>
            {!signedIn && <GuestNotice text="learn.loginToSave" compact/>}
            <Card variant="hero" to="/learn/course" testId="learn-course-link" icon={<Glyph name="books" size={32}/>} headingLevel={2}
                  title={t('supercourse.title')} description={t('supercourse.card')}/>
            <Section title={t('learn.trainers')}>
                <CardGrid>
                    {SCHOOL_CARDS.map((card) => (
                        <Card key={card.id} to={card.to} testId={`learn-${card.id}-link`} icon={<Glyph name={card.glyph} size={28}/>}
                              title={t(card.title)} description={'count' in card ? tp(card.countText, card.count) : t(card.text)}/>
                    ))}
                </CardGrid>
            </Section>
            <Section title={t('learn.lessons')}>
                {COURSES.map((course) => <CourseGroup key={course.id} course={course} progress={progress} signedIn={signedIn}/>)}
            </Section>
        </Page>
    );
}

/**
 * Lesson in the player: an unfinished one opens from the furthest step, a completed one from the start. The furthest step and the exam result
 * are saved on the server; a write failure is shown with a mark, and the lesson continues.
 */
export function LessonPage() {
    const {lessonId = ''} = useParams();
    const {t, language} = useI18n();
    const lesson = lessonById(lessonId);
    const [progress, loaded] = useProgress();
    const [saveError, setSaveError] = useState(false);
    const furthest = useRef(-1);

    const token = getToken();
    const saved = progress[lessonId];

    const save = (update: Parameters<typeof saveLessonProgress>[2]) => {
        if (!token) return;
        saveLessonProgress(token, lessonId, update)
            .then(() => setSaveError(false))
            .catch(() => setSaveError(true));
    };

    if (!lesson) {
        return (
            <div className="p-6 text-center text-boxwood-light">
                <p>{t('learn.notFound')}</p>
                <Link to="/learn" className="underline text-amber-300">{t('learn.toCourses')}</Link>
            </div>
        );
    }
    if (!loaded) return null;

    const following = nextLesson(lesson);
    // A completed lesson starts over; an unfinished one from the furthest step.
    const initialStep = saved && !saved.completed ? Math.min(saved.step, lesson.steps.length - 1) : 0;

    // The lesson fills the main board shell; the way back and a save error stand at the top of its left column (task 48.40).
    return (
        <div className="contents" data-testid="lesson-page">
            <LessonPlayer
                before={(
                    <>
                        <nav className="text-sm">
                            <Link to="/learn" className="underline text-amber-300">{t('learn.toCourses')}</Link>
                        </nav>
                        <ReservedSlot>
                            {saveError && <p role="alert" className="text-sm text-rose-300">{t('learn.saveFailed')}</p>}
                        </ReservedSlot>
                    </>
                )}
                key={`${lesson.id}-${language}`}
                lesson={lesson}
                initialStep={initialStep}
                onStep={(step) => {
                    if (step <= furthest.current) return;
                    furthest.current = step;
                    save({step, steps_total: lesson.steps.length});
                }}
                onFinish={({examScore, examTotal}) => save({
                    step: lesson.steps.length - 1, steps_total: lesson.steps.length, completed: true,
                    exam_score: examScore, exam_total: examTotal,
                })}
                finishActions={following ? (
                    <Link to={`/learn/${following.id}`}
                          className={buttonClasses('primary', 'lg')}>
                        {t('learn.nextLesson')}
                    </Link>
                ) : (
                    <Link to="/learn" className={buttonClasses('primary', 'lg')}>
                        {t('learn.toCourses')}
                    </Link>
                )}
            />
        </div>
    );
}
