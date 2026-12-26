// Lesson player (task 14.1): steps, a demonstration, "find the move" with responses to wrong moves and the opponent's reply,
// a multiple-choice question, an exam counting answers correct on the first try; school pages and saving progress.

import {act, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {setLanguage, translatePlural} from '../../../i18n';
import {LESSONS, lessonById} from '../../../content/lessons';
import {lessonPreview} from '../../../content/lessons/format';
import endgameExercises from '../../../content/endgames.json';
import {CLASSIC_IDS} from '../../../content/classics';
import {LessonPlayer} from '../LessonPlayer';
import {LearnPage, LessonPage} from '../LearnPage';
import {setToken} from '../../../services/authToken';

const lesson = lessonById('tactics-double-attack')!;

function square(sq: string): HTMLElement {
    const el = document.querySelector(`[data-square="${sq}"]`);
    if (!el) throw new Error(`no square ${sq}`);
    return el as HTMLElement;
}

function move(uci: string) {
    fireEvent.click(square(uci.slice(0, 2)));
    fireEvent.click(square(uci.slice(2, 4)));
}

const pieceOn = (sq: string) => square(sq).querySelector('img:not([aria-hidden])')?.getAttribute('alt') ?? null;

async function tick(ms: number) {
    await act(async () => {
        await vi.advanceTimersByTimeAsync(ms);
    });
}

const next = () => fireEvent.click(screen.getByRole('button', {name: /^(Next|Finish the lesson)$/}));

beforeEach(() => {
    setLanguage('en', {persist: false});
    localStorage.clear();
    vi.useFakeTimers({shouldAdvanceTime: true});
});

afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
});

/** The top-left square in DOM order: a8 when White is at the bottom, h1 when Black is. */
const topLeftSquare = () => document.querySelector('[data-square]')?.getAttribute('data-square');

describe('LessonPlayer', () => {
    it('shows the glossary terms the lesson teaches under its steps', () => {
        render(<MemoryRouter><LessonPlayer lesson={lesson}/></MemoryRouter>);
        expect(screen.getByTestId('lesson-term-fork')).toHaveTextContent('Fork');
    });

    it('keeps the board on the player\'s side while the opponent replies in "find the move"', async () => {
        render(<MemoryRouter><LessonPlayer lesson={lesson} initialStep={2}/></MemoryRouter>);
        expect(topLeftSquare()).toBe('a8');
        move('d5e7');  // after the player's move it is Black's turn, but the board must not turn over
        expect(topLeftSquare()).toBe('a8');
        await tick(700);
        expect(pieceOn('h8')).toBe('black king');
        expect(topLeftSquare()).toBe('a8');
    });

    it('goes through a whole lesson: demonstration, questions, exam', async () => {
        const onStep = vi.fn();
        const onFinish = vi.fn();
        render(<MemoryRouter><LessonPlayer lesson={lesson} onStep={onStep} onFinish={onFinish}/></MemoryRouter>);

        // 1. An explanation with arrows.
        expect(screen.getByTestId('lesson-counter')).toHaveTextContent('Step 1 of 6');
        expect(screen.getByTestId('board-arrow-c7e8')).toBeInTheDocument();
        next();

        // 2. Demonstration: the knight jumps to c7 and takes the rook.
        expect(pieceOn('b5')).toBe('white knight');
        await tick(8000);
        expect(pieceOn('a8')).toBe('white knight');
        expect(screen.getByRole('button', {name: 'Show again'})).toBeEnabled();
        next();

        // 3. "Find the move": its own response to the expected mistake, then the right move and the opponent's reply.
        expect(screen.getByRole('button', {name: 'Next'})).toBeDisabled();
        move('d5f6');
        expect(screen.getByTestId('lesson-feedback')).toHaveTextContent('the g7 pawn simply takes the knight');
        expect(pieceOn('d5')).toBe('white knight');  // the wrong move is not applied
        move('d5e7');
        expect(screen.getByTestId('lesson-feedback')).toHaveTextContent('Check and an attack on the queen');
        await tick(700);
        expect(pieceOn('h8')).toBe('black king');
        expect(screen.getByText('Now continue the line.')).toBeInTheDocument();
        move('e7c8');
        expect(screen.getByTestId('lesson-feedback')).toHaveTextContent('The queen is won.');
        next();

        // 4. A multiple-choice question: a wrong option, then the right one.
        fireEvent.click(screen.getByRole('button', {name: 'The knight threatened checkmate.'}));
        expect(screen.getByTestId('lesson-feedback')).toHaveTextContent('No mate here');
        // Not by colour alone (task 49.6): the wrong pick and the feedback carry a cross, the right answer a tick.
        // The picked option's name now starts with the spoken verdict ("Wrong answer: ...").
        expect(screen.getByRole('button', {name: /^Wrong answer:\s?The knight threatened checkmate\.$/}).querySelector('[data-testid="answer-mark-wrong"]')).not.toBeNull();
        expect(screen.getByTestId('lesson-feedback').querySelector('[data-testid="answer-mark-wrong"]')).not.toBeNull();
        expect(screen.getByRole('button', {name: 'Next'})).toBeDisabled();
        fireEvent.click(screen.getByRole('button', {name: /The check forced the king to move/}));
        expect(screen.getByTestId('lesson-feedback').querySelector('[data-testid="answer-mark-right"]')).not.toBeNull();
        next();

        // 5. A pawn fork with a hint.
        fireEvent.click(screen.getByRole('button', {name: 'Hint'}));
        expect(screen.getByTestId('puzzle-hint-d4')).toBeInTheDocument();
        move('d4d5');
        await tick(700);
        next();

        // 6. The result and the move to the exam.
        expect(screen.getByRole('button', {name: 'Finish the lesson'})).toBeEnabled();
        next();
        expect(onStep.mock.calls.map(([s]) => s)).toEqual([0, 1, 2, 3, 4, 5]);
        expect(screen.getByTestId('lesson-exam-intro')).toHaveTextContent('3 control questions');
        fireEvent.click(screen.getByRole('button', {name: 'Start the exam'}));
        // The glossary terms stay with the steps: the exam asks without them.
        expect(screen.queryByTestId('lesson-terms')).toBeNull();

        // Exam: the first question right, the second with a mistake, the third right → 2 of 3.
        move('d1d8');
        await tick(700);
        move('d8a5');
        next();
        fireEvent.click(screen.getByRole('button', {name: '♘d6+'}));
        fireEvent.click(screen.getByRole('button', {name: '♘c7+'}));
        next();
        move('c3c4');
        next();

        expect(screen.getByTestId('lesson-exam-result')).toHaveTextContent('Exam result: 2 of 3');
        expect(onFinish).toHaveBeenCalledWith({examScore: 2, examTotal: 3});
    });

    it('resumes a lesson from a saved step and can go back', () => {
        render(<MemoryRouter><LessonPlayer lesson={lesson} initialStep={3}/></MemoryRouter>);
        expect(screen.getByTestId('lesson-counter')).toHaveTextContent('Step 4 of 6');
        fireEvent.click(screen.getByRole('button', {name: 'Back'}));
        expect(screen.getByTestId('lesson-counter')).toHaveTextContent('Step 3 of 6');
    });

    it('lesson texts are in the player\'s language', () => {
        setLanguage('uk', {persist: false});
        render(<MemoryRouter><LessonPlayer lesson={lesson}/></MemoryRouter>);
        expect(screen.getByTestId('lesson-text')).toHaveTextContent('Подвійний удар — це хід');
        expect(screen.getByTestId('lesson-counter')).toHaveTextContent('Крок 1 з 6');
    });
});

describe('school pages', () => {
    function stubProgress(items: unknown[]) {
        const fetchMock = vi.fn(async (_input: string | URL | Request, init?: RequestInit) => ({
            ok: true, status: 200,
            json: async () => (init?.method === 'PUT' ? {} : items),
        }) as Response);
        vi.stubGlobal('fetch', fetchMock);
        return fetchMock;
    }

    it('the course list shows progress and the exam result', async () => {
        setToken('jwt');
        stubProgress([{lesson_id: 'tactics-double-attack', step: 5, steps_total: 6, completed: true, exam_score: 2, exam_total: 3}]);
        render(<MemoryRouter><LearnPage/></MemoryRouter>);
        expect(await screen.findByText('Exam 2/3')).toBeInTheDocument();
        // The whole card is the lesson's link (task 48.31); its action says what the click does.
        const card = screen.getByTestId('learn-lesson-tactics-double-attack');
        expect(card).toHaveAttribute('href', '/learn/tactics-double-attack');
        expect(within(card).getByTestId('position-card-action')).toHaveTextContent('Go through again');
        expect(within(card).getByText('Exam 2/3')).toBeInTheDocument();
        expect(within(card).getByText('Completed')).toBeInTheDocument();
    });

    it('school layout: "Big course" is the main card, courses and trainers are cards, a course has progress', async () => {
        setToken('jwt');
        stubProgress([{lesson_id: 'tactics-double-attack', step: 5, steps_total: 6, completed: true, exam_score: 2, exam_total: 3}]);
        render(<MemoryRouter><LearnPage/></MemoryRouter>);
        expect(screen.getByTestId('learn-course-link')).toHaveAttribute('href', '/learn/course');
        // The main card stands right under the page title: a second-level heading, the cards below keep the third.
        expect(within(screen.getByTestId('learn-course-link')).getByRole('heading', {level: 2})).toBeInTheDocument();
        const mates = screen.getByTestId('learn-mates-link');
        expect(mates).toHaveAttribute('href', '/learn/mates');
        // The title is the card heading, the description does not repeat it.
        expect(mates.querySelector('h3')).toHaveTextContent('Mating patterns course');
        expect(mates.querySelector('p')?.textContent).not.toContain('Mating patterns course');
        expect(screen.getByTestId('learn-guess-link')).toHaveAttribute('href', '/guess');
        // The glossary of chess terms (task 53.15).
        expect(screen.getByTestId('learn-glossary-link')).toHaveAttribute('href', '/learn/glossary');
        const bars = await screen.findAllByRole('progressbar');
        expect(bars.some((bar) => bar.getAttribute('aria-valuenow') === '1')).toBe(true);
    });

    it('without login — the lesson is available, but warns that progress will not be saved', () => {
        const fetchMock = stubProgress([]);
        render(<MemoryRouter><LearnPage/></MemoryRouter>);
        expect(screen.getByText('Log in to save your progress.')).toBeInTheDocument();
        const cards = screen.getAllByTestId(/^learn-lesson-/);
        expect(cards).toHaveLength(LESSONS.length);  // every lesson has its own card, a link with the action Start
        cards.forEach((card) => expect(within(card).getByTestId('position-card-action')).toHaveTextContent('Start'));
        expect(cards[0]).toHaveAttribute('href', '/learn/tactics-double-attack');
        expect(fetchMock).not.toHaveBeenCalled();
    });

    it('every lesson card draws the lesson\'s first position, from the side its board shows', () => {
        stubProgress([]);
        render(<MemoryRouter><LearnPage/></MemoryRouter>);
        expect(LESSONS.some((l) => lessonPreview(l)?.orientation === 'black')).toBe(true);  // some lessons are seen from Black's side
        // One lookup of the cards and plain DOM queries inside them: role queries over 118 boards of 64 squares took
        // over 5 s in CI with coverage on (train 182). The accessible heading is checked by role on the first card.
        const cards = new Map(screen.getAllByTestId(/^learn-lesson-/).map((card) => [card.dataset.testid, card]));
        expect(within(cards.get('learn-lesson-tactics-double-attack')!).getByRole('heading', {level: 4}))
            .toHaveTextContent(lessonById('tactics-double-attack')!.title.en);
        for (const l of LESSONS) {
            const card = cards.get(`learn-lesson-${l.id}`)!;
            expect(card.querySelector('h4')).toHaveTextContent(l.title.en);
            expect(card.querySelector('[data-testid="mini-diagram"]')).toHaveAttribute('data-orientation', lessonPreview(l)?.orientation);
        }
        // The double attack lesson opens on a knight fork: the knight, Black's king and rook and White's king - four pieces.
        const fork = cards.get('learn-lesson-tactics-double-attack')!.querySelector('[data-testid="mini-diagram"]')!;
        expect(fork.querySelectorAll('img')).toHaveLength(4);
    });

    // A course is a subsection. Plain DOM queries inside it, and one page per test: role queries over its 33 boards
    // and two renders of 118 cards were slow under coverage in CI (train 182).
    it('a course is a subsection: a guest sees its number of lessons and no bar', () => {
        const tactics = LESSONS.filter((l) => l.course === 'tactics').length;
        stubProgress([]);
        render(<MemoryRouter><LearnPage/></MemoryRouter>);
        const guestCourse = screen.getByTestId('learn-course-tactics');
        expect(guestCourse.querySelector('h3')).toHaveTextContent('Tactics');
        expect(within(guestCourse).getByText(`${tactics} lessons`)).toBeInTheDocument();
        expect(guestCourse.querySelector('[role="progressbar"]')).toBeNull();
    });

    it('a course is a subsection: a signed-in player sees the bar of its completed lessons', async () => {
        const tactics = LESSONS.filter((l) => l.course === 'tactics').length;
        setToken('jwt');
        stubProgress([
            {lesson_id: 'tactics-double-attack', step: 5, steps_total: 6, completed: true, exam_score: 2, exam_total: 3},
            {lesson_id: 'tactics-pin', step: 1, steps_total: 6, completed: false, exam_score: null, exam_total: null},
        ]);
        render(<MemoryRouter><LearnPage/></MemoryRouter>);
        const course = screen.getByTestId('learn-course-tactics');
        await waitFor(() => expect(course.querySelector('[role="progressbar"]')).toHaveAttribute('aria-valuenow', '1'));
        expect(within(course).getByText(`1 / ${tactics}`)).toBeInTheDocument();
        expect(within(screen.getByTestId('learn-lesson-tactics-pin')).getByTestId('position-card-action')).toHaveTextContent('Continue');
        expect(within(screen.getByTestId('learn-lesson-tactics-pin')).queryByText('Completed')).toBeNull();
    });

    it('the endgame trainer card counts its exercises from the catalogue, in both languages\' plural forms', () => {
        stubProgress([]);
        render(<MemoryRouter><LearnPage/></MemoryRouter>);
        expect(screen.getByTestId('learn-endgames-link')).toHaveTextContent(`${endgameExercises.length} endings against perfect defence`);
        expect(translatePlural('uk', 'endgames.card', 42)).toMatch(/^42 закінчення /);
        expect(translatePlural('uk', 'endgames.card', 45)).toMatch(/^45 закінчень /);
        expect(translatePlural('en', 'endgames.card', 1)).toMatch(/^1 ending against/);
    });

    it('the master games card counts the games of the collection (task 48.31, step 5)', () => {
        stubProgress([]);
        render(<MemoryRouter><LearnPage/></MemoryRouter>);
        expect(screen.getByTestId('learn-classics-link')).toHaveTextContent(`${CLASSIC_IDS.length} games by champions and masters`);
        expect(translatePlural('uk', 'classics.card', 55)).toMatch(/^55 партій /);
        expect(translatePlural('uk', 'classics.card', 52)).toMatch(/^52 партії /);
    });

    it('the lesson continues from a saved step and saves new steps', async () => {
        setToken('jwt');
        const fetchMock = stubProgress([{lesson_id: 'tactics-double-attack', step: 2, steps_total: 6, completed: false, exam_score: null, exam_total: null}]);
        render(
            <MemoryRouter initialEntries={['/learn/tactics-double-attack']}>
                <Routes><Route path="/learn/:lessonId" element={<LessonPage/>}/></Routes>
            </MemoryRouter>,
        );
        expect(await screen.findByTestId('lesson-counter')).toHaveTextContent('Step 3 of 6');
        await waitFor(() => {
            const put = fetchMock.mock.calls.find(([, init]) => init?.method === 'PUT');
            expect(put?.[0]).toMatch(/\/learn\/progress\/tactics-double-attack$/);
            expect(JSON.parse(String(put?.[1]?.body))).toEqual({step: 2, steps_total: 6});
        });
    });

    it('the lesson does not exist', () => {
        stubProgress([]);
        render(
            <MemoryRouter initialEntries={['/learn/nope']}>
                <Routes><Route path="/learn/:lessonId" element={<LessonPage/>}/></Routes>
            </MemoryRouter>,
        );
        expect(screen.getByText('There is no such lesson.')).toBeInTheDocument();
    });
});
