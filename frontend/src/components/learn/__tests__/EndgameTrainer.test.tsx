// Endgame trainer (task 14.4): exercise data, the catalogue of position cards (owner request of 24.12), the perfect
// defender's reply, a missed win, mate against the optimum, a held draw; the engine's fallback reply when the tablebases
// are unavailable; the computer's first move in a defence where the attacker starts (task 53.1) and the answers that
// belong to an attempt started again; the review schedule, the order of the must-know stages, the minimum marked
// Essential and the paired positions offered after a solved exercise (task 53.2). The tables and the server are mocked.

import {StrictMode} from 'react';
import {act, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {Chess} from 'chess.js';
import {EndgamesPage, EndgameTrainerPage, EXERCISES, MORE_EXERCISES, progressId} from '../EndgameTrainer';
import {MINIMUM, MUST_KNOW, STUDIES} from '../../../content/mustKnow';
import {CONTRASTS, otherSide, PAIRS} from '../../../content/endgamePairs';
import type {Contrast} from '../../../content/endgamePairs';
import {squareColor} from '../../../trainers/coordinates';
import {setToken} from '../../../services/authToken';
import {getFailures} from '../../../services/failures';
import {makeI18n, renderUiMessage} from '../../../i18n';
import {LIMIT_RETRIES, trainerVerdict} from '../../../services/tablebase';
import {playMove} from '../../../test/boardMoves';

const cell = (name: string) => document.querySelector(`[data-square="${name}"]`) as HTMLElement;

function stubProbe(answer: (fen: string) => unknown) {
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => ({
        ok: true, status: 200, json: async () => answer(JSON.parse(String(init?.body)).fen),
    } as Response));
    vi.stubGlobal('fetch', fetchMock);
    return fetchMock;
}

function open(id: string, strict = false) {
    const page = (
        <MemoryRouter initialEntries={[`/learn/endgames/${id}`]}>
            <Routes><Route path="/learn/endgames/:exerciseId" element={<EndgameTrainerPage/>}/></Routes>
        </MemoryRouter>
    );
    return render(strict ? <StrictMode>{page}</StrictMode> : page);
}

/** A tablebase stub whose answers wait: each request is held until the test answers it or fails it. */
function holdProbes() {
    const held: { fen: string; level?: string; answer: (json: unknown) => void; fail: () => void }[] = [];
    vi.stubGlobal('fetch', vi.fn((_url: string, init?: RequestInit) => new Promise<Response>((resolve, reject) => {
        const body = JSON.parse(String(init?.body));
        held.push({
            fen: body.fen, level: body.level,
            answer: (json) => resolve({ok: true, status: 200, json: async () => json} as Response),
            fail: () => reject(new TypeError('Failed to fetch')),
        });
    })));
    return held;
}

/** A server answer as fetch gives it. */
const answer = (json: unknown) => ({ok: true, status: 200, json: async () => json} as Response);

/** The path of a request without the API prefix: "/learn/endgame-reviews". */
const pathOf = (url: string) => new URL(url, 'http://localhost').pathname.replace(/^\/api\/v1/, '');

/**
 * A server stub answering by path: each route gives the JSON for a request's body (or a fixed JSON); a request no route
 * names fails the test.
 */
function stubRoutes(routes: Record<string, unknown>) {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
        const route = routes[pathOf(url)];
        if (route === undefined) throw new Error(`unexpected request ${pathOf(url)}`);
        const body = init?.body ? JSON.parse(String(init.body)) : undefined;
        return answer(typeof route === 'function' ? route(body) : route);
    });
    vi.stubGlobal('fetch', fetchMock);
    return fetchMock;
}

/** The bodies of the requests a stub got for a path. */
const bodiesTo = (fetchMock: ReturnType<typeof stubRoutes>, path: string) => fetchMock.mock.calls
    .filter(([url]) => pathOf(url) === path)
    .map(([, init]) => JSON.parse(String((init as RequestInit).body)));

/** A review schedule entry as the server sends it. */
const scheduled = (exercise_id: string, due_at: string, due: boolean, interval_days = 1) => ({exercise_id, due_at, interval_days, due});

/** The tables' answer after a defender's move when the draw is held and the attacker has nothing better: the attempt is solved. */
const HELD = {category: 'draw', dtm: 0, dtz: 0, best: null};
/** The tables' answer after a move that lets the win slip in the queen mate. */
const SLIPPED = {category: 'draw', dtm: 0, dtz: 0, best: {uci: 'e5e4', san: 'Ke4', category: 'draw', dtm: 0, dtz: 0}};

/** The piece on a square as the board names it ("white pawn"), or null on an empty square. */
const pieceOn = (square: string) => cell(square).querySelector('img')?.getAttribute('alt') ?? null;

/** The most pieces a position may have: the trainer's tablebase lookup refuses more (MAX_PIECES, src/services/tablebase.py). */
const TABLEBASE_PIECES = 7;
/** Defences where the attacker starts (tasks 53.1 and 53.5): the computer has the first move. */
const COMPUTER_STARTS = ['q_vs_c_pawn_white_starts', 'q_vs_a_pawn_white_starts', 'rook_last_rank_def', 'rook_frontal_def',
    'rook_a_pawn_def', 'rook_two_vs_one_def', 'knight_vs_rook_pawn_def', 'same_bishops_def', 'bn_vs_rook_def',
    'rb_vs_r_cochrane_def'];
/** The last-rank defence (1r4k1/R7/5KP1/8 w): White starts, the player holds with Black. */
const LAST_RANK = 'rook_last_rank_def';
/** White's first move there, as the tables answer it. */
const G7 = {category: 'draw', dtm: 0, dtz: 0, best: {uci: 'g6g7', san: 'g7', category: 'draw', dtm: 0, dtz: 0}};

afterEach(() => {
    vi.unstubAllGlobals();
    setToken(null);
});

describe('exercise data', () => {
    it('66 legal positions of at most seven pieces; the goal matches the tablebase result; for mates the optimum is within the limit', () => {
        expect(EXERCISES).toHaveLength(66);
        for (const e of EXERCISES) {
            const game = new Chess(e.fen);
            expect(game.isGameOver(), e.id).toBe(false);
            expect(game.board().flat().filter(Boolean).length, e.id).toBeLessThanOrEqual(TABLEBASE_PIECES);
            expect(e.result, e.id).toBe(e.goal === 'draw' ? 'draw' : 'win');
            if (e.goal === 'mate') expect(e.optimum! <= e.limit, e.id).toBe(true);
        }
    });

    it('the player has the first move except in the defences where the attacker starts; every mate starts with the player', () => {
        const computerStarts = (e: (typeof EXERCISES)[number]) => new Chess(e.fen).turn() !== (e.side === 'white' ? 'w' : 'b');
        expect(EXERCISES.filter(computerStarts).map((e) => e.id)).toEqual(COMPUTER_STARTS);
        expect(EXERCISES.filter((e) => e.goal === 'mate' && computerStarts(e))).toEqual([]);
    });

    it('the catalogue: every exercise once, in its subsection - the must-know stages, more exercises by goal, the studies', () => {
        render(<MemoryRouter><EndgamesPage/></MemoryRouter>);
        const cards = screen.getAllByTestId(/^endgame-/);
        expect(cards).toHaveLength(66);
        expect(new Set(cards.map((card) => card.dataset.testid)).size).toBe(66);
        expect(screen.getByTestId('endgame-lucena')).toHaveTextContent('Lucena');
        MUST_KNOW.forEach((ids, stage) => {
            const group = screen.getByTestId(`must-know-${stage + 1}`);
            expect(within(group).getAllByTestId(/^endgame-/).map((card) => card.dataset.testid)).toEqual(ids.map((id) => `endgame-${id}`));
        });
        expect(within(screen.getByTestId('endgames-more')).getAllByTestId(/^endgame-/)).toHaveLength(MORE_EXERCISES.length);
        expect(within(screen.getByTestId('endgames-more-mate')).getByTestId('endgame-kr_box')).toBeInTheDocument();
        const studies = within(screen.getByTestId('endgames-studies')).getAllByTestId(/^endgame-/).map((card) => card.dataset.testid);
        expect([...studies].sort()).toEqual(STUDIES.map((id) => `endgame-${id}`).sort());
        // The studies to win and to draw, by the exercise's goal.
        expect(within(screen.getByTestId('endgames-studies-draw')).getAllByTestId(/^endgame-/).map((card) => card.dataset.testid))
            .toEqual(['endgame-study_reti', 'endgame-study_kling_horwitz', 'endgame-study_grigoriev_1936_draw']);
        expect(within(screen.getByTestId('endgames-studies-win')).getByTestId('endgame-study_saavedra')).toBeInTheDocument();
    });

    it('a card: the diagram from the player\'s side, the task, a labelled button; the whole card opens the exercise', () => {
        render(<MemoryRouter><EndgamesPage/></MemoryRouter>);
        const card = screen.getByTestId('endgame-philidor');
        expect(card).toHaveAttribute('href', '/learn/endgames/philidor');
        expect(within(card).getByTestId('mini-diagram')).toHaveAttribute('data-orientation', 'black');
        expect(card).toHaveTextContent('Playing Black, hold the draw for');
        expect(within(card).getByTestId('position-card-action')).toHaveTextContent('Start');
        expect(within(screen.getByTestId('endgame-lucena')).getByTestId('mini-diagram')).toHaveAttribute('data-orientation', 'white');
    });

    it('a solved exercise is marked Completed, offers to go through it again and counts in its stage', async () => {
        setToken('jwt');
        stubRoutes({
            // The Lucena exercise writes its own record: the lesson of the same name has endgame-lucena (task 39.175).
            '/learn/progress': [{lesson_id: 'endgame-exercise-lucena', step: 0, steps_total: 1, completed: true, exam_score: null, exam_total: null}],
            '/learn/endgame-reviews': {items: [], due: 0, next_due_at: null},
        });
        render(<MemoryRouter><EndgamesPage/></MemoryRouter>);
        const card = screen.getByTestId('endgame-lucena');
        expect(await within(card).findByText('Completed')).toBeInTheDocument();
        expect(within(card).getByTestId('position-card-action')).toHaveTextContent('Go through again');
        expect(screen.getByTestId('must-know-2')).toHaveTextContent('Stage 2: mastered 1 of 9');
        expect(within(screen.getByTestId('endgame-philidor')).getByTestId('position-card-action')).toHaveTextContent('Start');
    });

    it('a passed school lesson of the same name leaves the exercise unpassed (task 39.175)', async () => {
        setToken('jwt');
        stubRoutes({
            '/learn/progress': [
                {lesson_id: 'endgame-lucena', step: 7, steps_total: 8, completed: true, exam_score: 3, exam_total: 3},
                {lesson_id: 'endgame-philidor', step: 0, steps_total: 1, completed: true, exam_score: null, exam_total: null},
            ],
            '/learn/endgame-reviews': {items: [], due: 0, next_due_at: null},
        });
        render(<MemoryRouter><EndgamesPage/></MemoryRouter>);
        expect(await within(screen.getByTestId('endgame-philidor')).findByText('Completed')).toBeInTheDocument();
        const card = screen.getByTestId('endgame-lucena');
        expect(within(card).queryByText('Completed')).toBeNull();
        expect(within(card).getByTestId('position-card-action')).toHaveTextContent('Start');
        await waitFor(() => expect(screen.getByTestId('must-know-2')).toHaveTextContent('Stage 2: mastered 1 of 9'));
        // The four exercises named like a lesson write their own records; the others keep endgame-<id>.
        expect(progressId('lucena')).toBe('endgame-exercise-lucena');
        expect(progressId('philidor')).toBe('endgame-philidor');
        expect(progressId('mating-kq')).toBe('endgame-mating-kq');
    });
});

describe('the must-know stages and the minimum (task 53.2)', () => {
    /** An exercise's family: mates, pawn endings (kings and pawns only), rook endings (no piece but rooks), the rest. */
    const family = (id: string) => {
        const exercise = EXERCISES.find((e) => e.id === id)!;
        if (exercise.goal === 'mate') return 0;
        const pieces = exercise.fen.split(' ')[0].replace(/[^a-z]/gi, '').toLowerCase().replace(/k/g, '');
        if (/^p*$/.test(pieces)) return 1;
        return /^[pr]*$/.test(pieces) ? 2 : 3;
    };
    const ascending = (values: number[]) => [...values].sort((a, b) => a - b);

    it('within each stage: mates, pawn endings, rook endings, then the rest', () => {
        for (const ids of MUST_KNOW) expect(ids.map(family), ids.join(' ')).toEqual(ascending(ids.map(family)));
        expect(MUST_KNOW.map((ids) => ids.map(family))).toEqual([[0, 0, 1, 1, 1, 1, 1, 3], [0, 1, 2, 2, 2, 2, 3, 3, 3], [0, 2, 3, 3, 3, 3, 3]]);
    });

    it('the minimum - simple mates, the square, key squares and opposition, Lucena and Philidor - is marked Essential, and only it', () => {
        expect(MINIMUM.filter((id) => !MUST_KNOW.flat().includes(id))).toEqual([]);
        expect(MINIMUM.map(family)).toEqual([0, 0, 1, 1, 1, 2, 2]);
        render(<MemoryRouter><EndgamesPage/></MemoryRouter>);
        const essential = screen.getAllByTestId(/^endgame-/).filter((card) => within(card).queryByText('Essential') !== null);
        expect(essential.map((card) => card.dataset.testid)).toEqual(MINIMUM.map((id) => `endgame-${id}`));
        expect(within(screen.getByTestId('endgame-lucena')).getByTestId('position-card-action')).toHaveTextContent('Start');
    });
});

describe('the other side of an ending: paired positions (task 53.2)', () => {
    /** The pieces of one side of an exercise's position, the king left out: "PR" for a rook and a pawn. */
    const pieces = (id: string, side: 'white' | 'black') => {
        const board = EXERCISES.find((e) => e.id === id)!.fen.split(' ')[0].replace(/[^a-z]/gi, '');
        const own = side === 'white' ? board.replace(/[a-z]/g, '') : board.replace(/[A-Z]/g, '').toUpperCase();
        return [...own.replace(/K/g, '')].sort().join('');
    };
    const other = (side: 'white' | 'black') => (side === 'white' ? 'black' : 'white');
    /** The structure of an exercise's position a pair keeps unless it names the difference: see CONTRASTS. */
    const structure = (id: string): Record<Contrast, number | boolean | null> => {
        const all = new Chess(EXERCISES.find((e) => e.id === id)!.fen).board().flat().filter((piece) => piece !== null);
        const pawnsOn = (files: string) => all.filter((piece) => piece.type === 'p' && files.includes(piece.square[0])).length;
        const bishops = all.filter((piece) => piece.type === 'b');
        const oneEach = bishops.length === 2 && bishops[0].color !== bishops[1].color;
        return {
            rookPawn: pawnsOn('ah'),
            bishopPawn: pawnsOn('cf'),
            bishopColours: oneEach ? squareColor(bishops[0].square) === squareColor(bishops[1].square) : null,
        };
    };

    it('each pair: a win for the stronger side and a held draw for the weaker side of one material; an exercise in one pair at most', () => {
        const ids = PAIRS.flatMap(([win, draw]) => [win, draw]);
        expect(new Set(ids).size).toBe(ids.length);
        for (const [win, draw] of PAIRS) {
            const [w, d] = [EXERCISES.find((e) => e.id === win)!, EXERCISES.find((e) => e.id === draw)!];
            expect([w.result, d.result], `${win} - ${draw}`).toEqual(['win', 'draw']);
            // The player wins with the stronger side and holds with the weaker one: the same two armies, sides swapped.
            expect(pieces(win, w.side), win).toBe(pieces(draw, other(d.side)));
            expect(pieces(win, other(w.side)), win).toBe(pieces(draw, d.side));
        }
        expect(pieces('lucena', 'white')).toBe('PR');
    });

    it('each pair keeps one structure, except the one difference it names: a rook\'s pawn, a bishop\'s pawn, the bishops\' colours', () => {
        for (const [win, draw, contrast] of PAIRS) {
            const [w, d] = [structure(win), structure(draw)];
            for (const feature of CONTRASTS) {
                const label = `${win} - ${draw}: ${feature}`;
                if (feature === contrast) expect(w[feature], label).not.toEqual(d[feature]);
                else expect(w[feature], label).toEqual(d[feature]);
            }
        }
        // Centurini's bishops are of one colour, the defence's of opposite colours (content/endgames.json, task 39.182).
        expect([structure('centurini').bishopColours, structure('opposite_bishops_def').bishopColours]).toEqual([true, false]);
    });

    it('the other side both ways, and none for an exercise without a pair', () => {
        expect([otherSide('lucena'), otherSide('philidor'), otherSide('kq_center')]).toEqual(['philidor', 'lucena', undefined]);
    });

    it('a held draw offers the win of the same ending, signed out too; Start again takes the offer away', async () => {
        stubRoutes({'/analysis/tablebase': HELD});
        open('philidor');
        await playMove('a6', 'b6');
        const offer = await screen.findByTestId('endgame-other-side');
        expect(offer).toHaveTextContent('Now the other side of this ending: win it with the stronger side.');
        expect(within(offer).getByTestId('other-side-lucena')).toHaveAttribute('href', '/learn/endgames/lucena');
        expect(within(offer).getByTestId('mini-diagram')).toHaveAttribute('data-orientation', 'white');
        fireEvent.click(screen.getByTestId('endgame-reset'));
        expect(screen.queryByTestId('endgame-other-side')).toBeNull();
    });

    it('the offer opens the pair afresh: no result, no offer and no review date of the exercise before', async () => {
        setToken('jwt');
        stubRoutes({
            '/analysis/tablebase': HELD,
            '/learn/progress/endgame-philidor': {lesson_id: 'endgame-philidor', step: 0, steps_total: 1, completed: true, exam_score: null, exam_total: null},
            '/learn/endgame-reviews/philidor': scheduled('philidor', '2026-12-26T12:00:00+00:00', false),
        });
        open('philidor');
        await playMove('a6', 'b6');
        expect(await screen.findByTestId('endgame-next-review')).toBeInTheDocument();
        fireEvent.click(within(screen.getByTestId('endgame-other-side')).getByTestId('other-side-lucena'));
        expect(await screen.findByRole('heading', {level: 1, name: 'Lucena position: building a bridge'})).toBeInTheDocument();
        expect(screen.queryByTestId('endgame-result')).toBeNull();
        expect(screen.queryByTestId('endgame-other-side')).toBeNull();
        expect(screen.queryByTestId('endgame-next-review')).toBeNull();
    });

    it('a failed attempt offers nothing', async () => {
        stubRoutes({'/analysis/tablebase': {category: 'win', dtm: 9, dtz: 9, best: null}});
        open('philidor');
        await playMove('a6', 'b6');
        expect(await screen.findByTestId('endgame-result')).toHaveTextContent('That move loses');
        expect(screen.queryByTestId('endgame-other-side')).toBeNull();
    });
});

describe('the review schedule (task 53.2)', () => {
    it('the exercises due now come first, as their own cards; the catalogue still shows each exercise once', async () => {
        setToken('jwt');
        stubRoutes({
            '/learn/progress': [],
            '/learn/endgame-reviews': {items: [scheduled('lucena', '2026-12-24T12:00:00+00:00', true, 7), scheduled('kq_center', '2026-12-25T09:00:00+00:00', true),
                scheduled('philidor', '2027-01-20T12:00:00+00:00', false, 30)], due: 2, next_due_at: '2027-01-20T12:00:00+00:00'},
        });
        render(<MemoryRouter><EndgamesPage/></MemoryRouter>);
        const review = await screen.findByTestId('endgames-review');
        expect(review).toHaveTextContent('Due now: 2');
        expect(within(review).getAllByTestId(/^review-/).map((card) => card.dataset.testid)).toEqual(['review-lucena', 'review-kq_center']);
        expect(within(review).getByTestId('review-lucena')).toHaveAttribute('href', '/learn/endgames/lucena');
        expect(screen.queryByTestId('endgames-review-next')).toBeNull();
        expect(screen.getAllByTestId(/^endgame-/)).toHaveLength(66);
        // The review comes before the must-know stages.
        expect(review.compareDocumentPosition(screen.getByTestId('must-know')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    });

    it('nothing due: the day the next position comes back', async () => {
        setToken('jwt');
        stubRoutes({
            '/learn/progress': [],
            '/learn/endgame-reviews': {items: [scheduled('philidor', '2027-01-20T12:00:00+00:00', false, 30)], due: 0, next_due_at: '2027-01-20T12:00:00+00:00'},
        });
        render(<MemoryRouter><EndgamesPage/></MemoryRouter>);
        expect(await screen.findByTestId('endgames-review-next')).toHaveTextContent('Nothing to review today. The next position comes back on 20 Jan 2027.');
        expect(screen.queryAllByTestId(/^review-/)).toEqual([]);
    });

    it('no subsection with nothing on the schedule, nor without login (then the schedule is not asked for)', async () => {
        setToken('jwt');
        const fetchMock = stubRoutes({'/learn/progress': [], '/learn/endgame-reviews': {items: [], due: 0, next_due_at: null}});
        const {unmount} = render(<MemoryRouter><EndgamesPage/></MemoryRouter>);
        await act(async () => {});
        expect(fetchMock.mock.calls.map(([url]) => pathOf(url)).sort()).toEqual(['/learn/endgame-reviews', '/learn/progress']);
        expect(screen.queryByTestId('endgames-review')).toBeNull();
        unmount();
        setToken(null);
        fetchMock.mockClear();
        render(<MemoryRouter><EndgamesPage/></MemoryRouter>);
        await act(async () => {});
        expect(fetchMock).not.toHaveBeenCalled();
        expect(screen.queryByTestId('endgames-review')).toBeNull();
    });

    it('a held draw goes to the schedule as solved; the page says when the position comes back, until Start again', async () => {
        setToken('jwt');
        const fetchMock = stubRoutes({
            '/analysis/tablebase': HELD,
            '/learn/progress/endgame-kp-opposition-def': {lesson_id: 'endgame-kp-opposition-def', step: 0, steps_total: 1, completed: true, exam_score: null, exam_total: null},
            '/learn/endgame-reviews/kp_opposition_def': scheduled('kp_opposition_def', '2026-12-26T12:00:00+00:00', false),
        });
        open('kp_opposition_def');
        await playMove('e8', 'd7');
        expect(await screen.findByTestId('endgame-result')).toHaveTextContent('Draw held!');
        expect(await screen.findByTestId('endgame-next-review')).toHaveTextContent('This position comes back for review on 26 Dec 2026.');
        expect(bodiesTo(fetchMock, '/learn/endgame-reviews/kp_opposition_def')).toEqual([{solved: true}]);
        fireEvent.click(screen.getByTestId('endgame-reset'));
        expect(screen.queryByTestId('endgame-next-review')).toBeNull();
    });

    it('a failed attempt goes to the schedule as not solved; without login nothing is sent', async () => {
        setToken('jwt');
        const fetchMock = stubRoutes({
            '/analysis/tablebase': SLIPPED,
            '/learn/endgame-reviews/kq_center': scheduled('kq_center', '2026-12-26T12:00:00+00:00', false),
        });
        const {unmount} = open('kq_center');
        await playMove('b1', 'b8');
        expect(await screen.findByTestId('endgame-next-review')).toHaveTextContent('26 Dec 2026');
        expect(bodiesTo(fetchMock, '/learn/endgame-reviews/kq_center')).toEqual([{solved: false}]);
        unmount();
        setToken(null);
        fetchMock.mockClear();
        open('kq_center');
        await playMove('b1', 'b8');
        expect(await screen.findByTestId('endgame-result')).toHaveTextContent('let the win slip');
        expect(fetchMock.mock.calls.map(([url]) => pathOf(url))).toEqual(['/analysis/tablebase']);
        expect(screen.queryByTestId('endgame-next-review')).toBeNull();
    });

    it('the ceiling of positions in review is told as the server names it, and no date is shown', async () => {
        setToken('jwt');
        vi.stubGlobal('fetch', vi.fn(async (url: string) => pathOf(url) === '/analysis/tablebase'
            ? answer(SLIPPED)
            : {ok: false, status: 409, json: async () => ({detail: {code: 'endgame_review_limit', params: {max: 300}, message: '…'}})} as Response));
        open('kq_center');
        await playMove('b1', 'b8');
        const {t} = makeI18n('en');
        await vi.waitFor(() => expect(getFailures().map((notice) => renderUiMessage(notice.message, t)))
            .toContain('Too many endgame positions in review (limit 300)'));
        expect(screen.queryByTestId('endgame-next-review')).toBeNull();
    });

    it('only the latest attempt\'s answer is shown: an earlier one arriving late is dropped', async () => {
        setToken('jwt');
        const held: ((json: unknown) => void)[] = [];
        vi.stubGlobal('fetch', vi.fn((url: string) => pathOf(url) === '/analysis/tablebase'
            ? Promise.resolve(answer(SLIPPED))
            : new Promise<Response>((resolve) => { held.push((json) => resolve(answer(json))); })));
        open('kq_center');
        await playMove('b1', 'b8');
        await screen.findByTestId('endgame-result');
        fireEvent.click(screen.getByTestId('endgame-reset'));
        await playMove('b1', 'b8');
        await screen.findByTestId('endgame-result');
        expect(held).toHaveLength(2);
        await act(async () => held[1](scheduled('kq_center', '2026-12-26T12:00:00+00:00', false)));
        expect(screen.getByTestId('endgame-next-review')).toHaveTextContent('26 Dec 2026');
        await act(async () => held[0](scheduled('kq_center', '2027-03-01T12:00:00+00:00', false, 90)));
        expect(screen.getByTestId('endgame-next-review')).toHaveTextContent('26 Dec 2026');
    });
});

describe('playing against the tables', () => {
    it('the player\'s move — the defender replies with the best move, the counter grows', async () => {
        const fetchMock = stubProbe(() => ({category: 'loss', dtm: -16, dtz: -16,
            best: {uci: 'e5e4', san: 'Ke4', category: 'win', dtm: 15, dtz: 15}}));
        open('kq_center');
        await playMove('b1', 'f1');
        expect(await screen.findByTestId('endgame-moves')).toHaveTextContent('Moves: 1 · optimum 9 · limit 17');
        expect(cell('e4').querySelector('img')?.getAttribute('alt')).toBe('black king');
        const body = JSON.parse(String((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].body));
        expect(body.fen).toContain('8/8/8/4k3/8/8/8/K4Q2 b');
    });

    it('a move that lets the win slip — the task is not completed', async () => {
        stubProbe(() => ({category: 'draw', dtm: 0, dtz: 0, best: {uci: 'e5e4', san: 'Ke4', category: 'draw', dtm: 0, dtz: 0}}));
        open('kq_center');
        await playMove('b1', 'b8');
        expect(await screen.findByTestId('endgame-result')).toHaveTextContent('let the win slip');
    });

    it('defence: a move that loses — a failure', async () => {
        stubProbe(() => ({category: 'win', dtm: 9, dtz: 9, best: null}));
        open('kp_opposition_def');
        await playMove('e8', 'd7');
        expect(await screen.findByTestId('endgame-result')).toHaveTextContent('That move loses');
    });
});

describe('the computer starts (task 53.1)', () => {
    it('a defence where the attacker starts: the computer moves first, the board waits for it, the counter starts at nought', async () => {
        const probes = holdProbes();
        open(LAST_RANK);
        expect(screen.getByText('The opponent is thinking…')).toBeInTheDocument();
        expect(probes.map(({fen, level}) => [fen, level])).toEqual([['1r4k1/R7/5KP1/8/8/8/8/8 w - - 0 1', 'perfect']]);
        // While the computer thinks nothing moves: neither the player's rook nor a white piece.
        await playMove('b8', 'b6');
        await playMove('g6', 'g7');
        expect([pieceOn('b8'), pieceOn('g6'), probes.length]).toEqual(['black rook', 'white pawn', 1]);
        await act(async () => probes[0].answer(G7));
        expect([pieceOn('g6'), pieceOn('g7')]).toEqual([null, 'white pawn']);
        expect(screen.getByTestId('endgame-moves')).toHaveTextContent('Moves: 0 of 15');
        expect(screen.queryByText('The opponent is thinking…')).toBeNull();
        await playMove('b8', 'b6');
        expect(probes[1].fen).toContain('6k1/R5P1/1r3K2/8/8/8/8/8 w');
        expect(screen.getByTestId('endgame-moves')).toHaveTextContent('Moves: 1 of 15');
    });

    it('an answer of an attempt started again is dropped: the board waits for the new one (and React repeating the effect)', async () => {
        const probes = holdProbes();
        open(LAST_RANK, true);
        // Development's repeated effect asked twice; the first answer belongs to the run React threw away.
        expect(probes).toHaveLength(2);
        await act(async () => probes[0].answer({...G7, best: {...G7.best, uci: 'a7a6', san: 'Ra6'}}));
        await playMove('b8', 'b6');
        expect([pieceOn('a7'), pieceOn('b8'), probes.length]).toEqual(['white rook', 'black rook', 2]);
        await act(async () => probes[1].answer(G7));
        expect([pieceOn('a7'), pieceOn('g7')]).toEqual(['white rook', 'white pawn']);
        // "Start again" while the computer thinks over its first move: the late answer is dropped the same way.
        fireEvent.click(screen.getByTestId('endgame-reset'));
        expect(probes).toHaveLength(3);
        await act(async () => probes[1].answer(G7));
        await act(async () => probes[2].answer({...G7, best: {...G7.best, uci: 'f6e6', san: 'Ke6'}}));
        expect([pieceOn('g6'), pieceOn('e6'), pieceOn('f6')]).toEqual(['white pawn', 'white king', null]);
    });

    it('the first move cannot be had: a notice, the board stays still; Start again asks again at the level chosen now', async () => {
        const probes = holdProbes();
        open(LAST_RANK);
        await act(async () => probes[0].fail());
        expect(screen.getByRole('alert')).toHaveTextContent('No connection to the server');
        expect(screen.queryByText('The opponent is thinking…')).toBeNull();
        await playMove('b8', 'b6');
        await playMove('g6', 'g7');
        expect([pieceOn('b8'), pieceOn('g6'), probes.length]).toEqual(['black rook', 'white pawn', 1]);
        fireEvent.click(screen.getByTestId('endgame-level-club'));
        fireEvent.click(screen.getByTestId('endgame-reset'));
        expect(probes.map(({level}) => level)).toEqual(['perfect', 'club']);
        expect(screen.queryByRole('alert')).toBeNull();
        // The new attempt waits for the computer again.
        expect(screen.getByText('The opponent is thinking…')).toBeInTheDocument();
        await playMove('b8', 'b6');
        expect([pieceOn('b8'), probes.length]).toEqual(['black rook', 2]);
        await act(async () => probes[1].answer(G7));
        expect(pieceOn('g7')).toBe('white pawn');
    });

    it('the tables give no first move: a notice, the board stays still; an engine answer shows its mark', async () => {
        const probes = holdProbes();
        open(LAST_RANK);
        await act(async () => probes[0].answer({...G7, best: null}));
        expect(screen.getByRole('alert')).toHaveTextContent('The computer\'s first move did not come');
        await playMove('b8', 'b6');
        await playMove('g6', 'g7');
        expect([pieceOn('b8'), pieceOn('g6'), probes.length]).toEqual(['black rook', 'white pawn', 1]);
        fireEvent.click(screen.getByTestId('endgame-reset'));
        await act(async () => probes[1].answer({...G7, source: 'engine'}));
        expect(pieceOn('g7')).toBe('white pawn');
        expect(screen.getByTestId('endgame-engine-fallback')).toBeInTheDocument();
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('Start again while the opponent thinks over the player\'s move: its late answer does not land on the new board', async () => {
        const probes = holdProbes();
        open('kq_center');
        await playMove('b1', 'f1');
        fireEvent.click(screen.getByTestId('endgame-reset'));
        await act(async () => probes[0].answer({category: 'loss', dtm: -16, dtz: -16,
            best: {uci: 'e5e4', san: 'Ke4', category: 'win', dtm: 15, dtz: 15}}));
        expect([pieceOn('b1'), pieceOn('e5'), pieceOn('e4')]).toEqual(['white queen', 'black king', null]);
        expect(screen.getByTestId('endgame-moves')).toHaveTextContent('Moves: 0 · optimum 9 · limit 17');
        // The new attempt plays at once.
        await playMove('b1', 'f1');
        expect(probes).toHaveLength(2);
    });
});

/** A refusal by the request limit as the server sends it (src/api/rate_limit.py). */
const limited = () => ({ok: false, status: 429, headers: new Headers({'Retry-After': '4'}),
    json: async () => ({detail: {code: 'engine_rate_limited', params: {retry_after: 4}, message: 'Too many engine requests'}})} as Response);
const KE4 = {category: 'loss', dtm: -16, dtz: -16, best: {uci: 'e5e4', san: 'Ke4', category: 'win', dtm: 15, dtz: 15}};
const tablebaseCalls = (fetchMock: ReturnType<typeof vi.fn>) => fetchMock.mock.calls
    .filter(([url]) => pathOf(String(url)) === '/analysis/tablebase').length;

describe('the request limit (task 48.44: a fast king and pawn ending was refused at the 31st move in a minute)', () => {
    afterEach(() => vi.useRealTimers());

    it('a refusal is waited out: the move stays, a note says when, the opponent answers after the pause', async () => {
        vi.useFakeTimers({shouldAdvanceTime: true});
        const fetchMock = vi.fn().mockResolvedValueOnce(limited()).mockResolvedValue(answer(KE4));
        vi.stubGlobal('fetch', fetchMock);
        open('kq_center');
        await playMove('b1', 'f1');
        expect(await screen.findByTestId('endgame-limit-wait')).toHaveTextContent('the opponent answers in 4 s');
        expect([pieceOn('f1'), pieceOn('e5')]).toEqual(['white queen', 'black king']);
        expect(screen.queryByRole('alert')).toBeNull();
        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        await waitFor(() => expect(pieceOn('e4')).toBe('black king'));
        expect(screen.queryByTestId('endgame-limit-wait')).toBeNull();
        expect(screen.getByTestId('endgame-moves')).toHaveTextContent('Moves: 1 · optimum 9 · limit 17');
        expect(tablebaseCalls(fetchMock)).toBe(2);
    });

    it('refused again and again: after the retries the refusal is shown and the move is taken back', async () => {
        vi.useFakeTimers({shouldAdvanceTime: true});
        const fetchMock = vi.fn().mockImplementation(async () => limited());
        vi.stubGlobal('fetch', fetchMock);
        open('kq_center');
        await playMove('b1', 'f1');
        for (let pause = 0; pause < LIMIT_RETRIES; pause++) {
            await screen.findByTestId('endgame-limit-wait');
            await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        }
        expect(await screen.findByRole('alert')).toHaveTextContent('Too many engine requests');
        expect([pieceOn('b1'), pieceOn('f1')]).toEqual(['white queen', null]);
        expect(screen.queryByTestId('endgame-limit-wait')).toBeNull();
        expect(tablebaseCalls(fetchMock)).toBe(LIMIT_RETRIES + 1);
    });

    it('Start again before the refusal comes: neither its note nor the late answer reach the new board', async () => {
        vi.useFakeTimers({shouldAdvanceTime: true});
        let refuse: (response: Response) => void = () => {};
        const fetchMock = vi.fn()
            .mockImplementationOnce(() => new Promise<Response>((resolve) => { refuse = resolve; }))
            .mockResolvedValue(answer(KE4));
        vi.stubGlobal('fetch', fetchMock);
        open('kq_center');
        await playMove('b1', 'f1');
        fireEvent.click(screen.getByTestId('endgame-reset'));
        await act(async () => refuse(limited()));
        expect(screen.queryByTestId('endgame-limit-wait')).toBeNull();
        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        expect([pieceOn('b1'), pieceOn('e5'), pieceOn('e4')]).toEqual(['white queen', 'black king', null]);
        expect(screen.queryByTestId('endgame-limit-wait')).toBeNull();
        expect(tablebaseCalls(fetchMock)).toBe(1);                // the old position is not asked for again
    });

    it('the page closed during the pause: the position is not asked for again', async () => {
        vi.useFakeTimers({shouldAdvanceTime: true});
        const fetchMock = vi.fn().mockResolvedValueOnce(limited()).mockResolvedValue(answer(KE4));
        vi.stubGlobal('fetch', fetchMock);
        const {unmount} = open('kq_center');
        await playMove('b1', 'f1');
        await screen.findByTestId('endgame-limit-wait');
        unmount();
        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        expect(tablebaseCalls(fetchMock)).toBe(1);
    });
});

describe('tablebases unavailable — the engine replies', () => {
    it('a disputed engine evaluation does not break the task, a note is visible', async () => {
        stubProbe(() => ({category: 'maybe-win', dtm: null, dtz: null, source: 'engine',
            best: {uci: 'e5e4', san: 'Ke4', category: null, dtm: null, dtz: null}}));
        open('kq_center');
        await playMove('b1', 'f1');
        expect(await screen.findByTestId('endgame-engine-fallback')).toHaveTextContent('The endgame tablebases are unavailable right now');
        expect(screen.queryByTestId('endgame-result')).toBeNull();
        expect(cell('e4').querySelector('img')?.getAttribute('alt')).toBe('black king');
    });

    it('verdict rules: for the tables — strict, for the engine — only a clear evaluation', () => {
        const probe = (category: string, source: 'tablebase' | 'engine') => ({category, dtm: null, dtz: null, best: null, source});
        expect(trainerVerdict(probe('maybe-loss', 'tablebase'), true)).toBe('winLost');
        expect(trainerVerdict(probe('maybe-loss', 'engine'), true)).toBe('continue');
        expect(trainerVerdict(probe('maybe-win', 'engine'), true)).toBe('continue');
        expect(trainerVerdict(probe('draw', 'engine'), true)).toBe('winLost');
        expect(trainerVerdict(probe('loss', 'engine'), true)).toBe('continue');
        expect(trainerVerdict(probe('maybe-win', 'tablebase'), false)).toBe('drawLost');
        expect(trainerVerdict(probe('maybe-win', 'engine'), false)).toBe('continue');
        expect(trainerVerdict(probe('win', 'engine'), false)).toBe('drawLost');
    });
});
