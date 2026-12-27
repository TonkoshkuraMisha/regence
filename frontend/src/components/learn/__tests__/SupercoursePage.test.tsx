// The big course (task 27.6): levels, branches, empty modules are visible only in the skeleton; auto-credit of modules by completed
// steps (task 6 of the 18.11 plan) and a manual "module passed" mark for modules without checkable steps. A module is a card
// (task 48.31, step 6): the diagram of its first step with a position and a button to its next step.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter, Route, Routes, useLocation} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {SupercoursePage} from '../SupercoursePage';
import {setToken} from '../../../services/authToken';
import {MiniDiagram, POSITION_CARD_DIAGRAM_PX} from '../../ui';
import {lessonById} from '../../../content/lessons';
import {lessonPreview} from '../../../content/lessons/format';

// All course modules are filled in; to check the "skeleton" mode, module T3.2 is replaced with an empty one, and E3.1 has steps in progress.
vi.mock('../../../content/supercourse', async (importOriginal) => {
    const original = await importOriginal<typeof import('../../../content/supercourse')>();
    return {
        ...original,
        COURSE: original.COURSE.map((m) => (m.code === 'T3.2' ? {...m, steps: []}
            : m.code === 'E3.1' ? {...m, steps: [], draft: m.steps} : m)),
    };
});

beforeEach(() => setToken('jwt'));
afterEach(() => {
    vi.unstubAllGlobals();
    setToken(null);
});

describe('The big course', () => {
    it('level 1, the skeleton and a module mark', async () => {
        const calls: [string, RequestInit | undefined][] = [];
        vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
            calls.push([String(url), init]);
            const body = init?.method === 'PUT' ? {lesson_id: 'course-o1-3', step: 0, steps_total: 1, completed: true}
                : String(url).includes('/course-progress') ? {
                    // Auto-credit: T1.1 — the lesson and three fork themes are done; for T1.4 only the lesson is done.
                    lessons: ['tactics-double-attack', 'tactics-skewer'], themes: ['fork', 'fork_knight', 'fork_pawn'],
                    trainers: [], exams: {}}
                : String(url).includes('/exam') ? {results: {level0: {estimate: 900}, level1: {estimate: 950}}}
                : String(url).includes('/puzzles/training') ? {window: 10, pass: 8, themes: [
                    {code: 'fork', section: 'A', stage: 1, recent: '', solved: 0, mastered: false, available: [30, 30, 30, 30], ready: true},
                    {code: 'pin', section: 'B', stage: 1, recent: '', solved: 0, mastered: false, available: [0, 0, 0, 0], ready: false}]}
                    : [{lesson_id: 'course-t1-2', step: 0, steps_total: 1, completed: true}];
            return {ok: true, json: async () => body} as Response;
        }));
        await act(async () => render(<MemoryRouter><SupercoursePage/></MemoryRouter>));
        expect(screen.getByTestId('course-module-T0.0')).toHaveTextContent('Board, pieces and captures');
        // The level 0 exam is passed (≥ 800), level 1 is not (< 1000).
        expect(screen.getByTestId('course-exam-target-0')).toHaveTextContent('Level passed');
        await act(async () => fireEvent.click(screen.getByTestId('course-level-1')));
        // T1.2 was marked manually earlier, T1.1 is closed by auto-credit, T1.4 is not (the theme is not passed).
        expect(screen.getByTestId('course-level-1')).toHaveTextContent('2/');
        expect(screen.getByTestId('course-step-done-T1.1-1')).toBeTruthy();
        expect(screen.getByTestId('course-step-done-T1.4-0')).toBeTruthy();
        expect(screen.queryByTestId('course-step-done-T1.4-1')).toBeNull();
        // Modules with checkable steps have no manual mark.
        expect(screen.queryByTestId('course-done-T1.1')).toBeNull();
        expect(screen.queryByTestId('course-done-T1.4')).toBeNull();
        await act(async () => fireEvent.click(screen.getByTestId('course-level-3')));
        expect(screen.queryByTestId('course-module-T3.2')).toBeNull();  // a module without steps is hidden
        expect(screen.queryByTestId('course-module-E3.1')).toBeNull();  // a draft is not visible to the player
        expect(screen.queryByTestId('course-coverage')).toBeNull();
        fireEvent.click(screen.getByTestId('course-skeleton'));
        expect(screen.getByTestId('course-module-T3.2')).toHaveTextContent('coming soon');
        // Skeleton for the author: steps in progress are marked, coverage by levels and branches.
        expect(screen.getByTestId('course-draft-E3.1')).toHaveTextContent('draft');
        expect(screen.getByTestId('course-module-E3.1')).not.toHaveTextContent('coming soon');
        expect(screen.getByTestId('coverage-3-E')).toHaveTextContent('1 draft');
        expect(screen.getByTestId('coverage-3-T')).toHaveTextContent('1 empty');
        await act(async () => fireEvent.click(screen.getByTestId('course-level-1')));
        expect(screen.getByTestId('course-exam-target-1')).toHaveTextContent('at least 1000');
        expect(screen.getByTestId('course-step-empty-pin')).toHaveTextContent('no puzzles yet');  // T1.2: the theme has no puzzles
        // A module made only of a repertoire has nothing to check — the player marks it themselves.
        await act(async () => fireEvent.click(screen.getByTestId('course-done-O1.3')));
        const put = calls.find(([, init]) => init?.method === 'PUT')!;
        expect(put[0]).toContain('/learn/progress/course-o1-3');
        expect(screen.queryByTestId('course-done-O1.3')).toBeNull();
    });

    it('a ?level=N&module=CODE link from the game summary opens the level and highlights the module', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, json: async () => []}) as unknown as Response));
        await act(async () => render(<MemoryRouter initialEntries={['/learn/course?level=1&module=T1.1']}><SupercoursePage/></MemoryRouter>));
        expect(screen.getByTestId('course-level-1').getAttribute('aria-selected')).toBe('true');
        expect(screen.getByTestId('course-module-T1.1').getAttribute('aria-current')).toBe('true');
        expect(screen.getByTestId('course-module-T1.2').getAttribute('aria-current')).toBeNull();
    });
});

/** Where a click led: the path and the navigation state. */
function Where() {
    const location = useLocation();
    return <p data-testid="where">{location.pathname} {JSON.stringify(location.state)}</p>;
}

/** The course page at a level, with a probe for where its links lead. */
async function openCourse(level: number) {
    await act(async () => render(
        <MemoryRouter initialEntries={[`/learn/course?level=${level}`]}>
            <Routes>
                <Route path="/learn/course" element={<SupercoursePage/>}/>
                <Route path="*" element={<Where/>}/>
            </Routes>
        </MemoryRouter>));
}

/**
 * A player's progress: the double attack and skewer lessons and the three fork topics done (T1.1 closes by auto-credit,
 * T1.4 is half done), T1.2 marked by hand, and the pin topic without puzzles yet.
 */
function stubProgress() {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
        const path = String(url);
        const body = path.includes('/course-progress')
            ? {lessons: ['tactics-double-attack', 'tactics-skewer'], themes: ['fork', 'fork_knight', 'fork_pawn'], trainers: [], exams: {}}
            : path.includes('/exam') ? {results: {}}
            : path.includes('/puzzles/training') ? {window: 10, pass: 8, themes: [
                {code: 'pin', section: 'B', stage: 1, recent: '', solved: 0, mastered: false, available: [0, 0, 0, 0], ready: false}]}
            : [{lesson_id: 'course-t1-2', step: 0, steps_total: 1, completed: true}];
        return {ok: true, json: async () => body} as Response;
    }));
}

describe('The module cards', () => {
    it("a card draws its first lesson's position, the size of the position cards", async () => {
        stubProgress();
        const expected = lessonPreview(lessonById('tactics-double-attack')!)!;
        const reference = render(<MiniDiagram fen={expected.fen} orientation={expected.orientation} size={POSITION_CARD_DIAGRAM_PX}/>);
        const drawn = reference.getByTestId('mini-diagram').outerHTML;
        reference.unmount();
        await openCourse(1);
        const card = screen.getByTestId('course-module-T1.1');
        expect(card.querySelector('[data-testid="mini-diagram"]')!.outerHTML).toBe(drawn);
        // An exam module has no position to draw.
        expect(screen.getByTestId('course-module-X1').querySelector('[data-testid="mini-diagram"]')).toBeNull();
    });

    it('the button names the step it opens: again for a done module, on for a half-done one', async () => {
        stubProgress();
        await openCourse(1);
        const next = (code: string) => screen.getByTestId(`course-next-${code}`);
        // T1.1 is closed by auto-credit and T1.2 was marked by hand: both start over from their first step.
        // The button shows its word; its accessible name adds the step it opens.
        expect(next('T1.1')).toHaveTextContent(/^Go through again$/);
        expect(next('T1.1')).toHaveAccessibleName('Go through again: Double attack');
        expect(next('T1.1').title).toBe('Double attack');
        expect(next('T1.2')).toHaveAccessibleName(/^Go through again: /);
        // T1.4: its lesson is done, its topic is not.
        expect(next('T1.4')).toHaveTextContent(/^Continue$/);
        expect(next('T1.4')).toHaveAccessibleName('Continue: Puzzles: Skewer');
        expect(next('X1')).toHaveAccessibleName(/^Start: /);
        fireEvent.click(next('T1.4'));
        expect(screen.getByTestId('where')).toHaveTextContent('/puzzles {"train":{"theme":"skewer","blind":false}}');
    });

    it('a click on the diagram opens the step whose position it is, not the next step', async () => {
        stubProgress();
        await openCourse(1);
        // T1.4's button leads to its topic; its diagram is its lesson's position.
        fireEvent.click(screen.getByTestId('course-module-T1.4').querySelector('[data-testid="course-module-diagram"]')!);
        expect(screen.getByTestId('where')).toHaveTextContent('/learn/tactics-skewer');
    });

    it('a guest starts every module, and nothing is asked of the server', async () => {
        setToken(null);
        const fetchSpy = vi.fn();
        vi.stubGlobal('fetch', fetchSpy);
        await openCourse(0);
        const buttons = screen.getAllByTestId(/^course-next-/);
        expect(buttons.length).toBeGreaterThan(3);
        expect(buttons.filter((button) => button.textContent !== 'Start'
            || !button.getAttribute('aria-label')!.startsWith('Start: '))).toEqual([]);
        expect(fetchSpy).not.toHaveBeenCalled();
    });
});
