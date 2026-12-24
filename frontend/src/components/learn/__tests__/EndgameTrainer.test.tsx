// Endgame trainer (task 14.4): exercise data, the catalogue of position cards (owner request of 24.12), the perfect
// defender's reply, a missed win, mate against the optimum, a held draw; the engine's fallback reply when the tablebases
// are unavailable. The tables are mocked.

import {render, screen, within} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {Chess} from 'chess.js';
import {EndgamesPage, EndgameTrainerPage, EXERCISES, MORE_EXERCISES} from '../EndgameTrainer';
import {MUST_KNOW, STUDIES} from '../../../content/mustKnow';
import {setToken} from '../../../services/authToken';
import {trainerVerdict} from '../../../services/tablebase';
import {playMove} from '../../../test/boardMoves';

const cell = (name: string) => document.querySelector(`[data-square="${name}"]`) as HTMLElement;

function stubProbe(answer: (fen: string) => unknown) {
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => ({
        ok: true, status: 200, json: async () => answer(JSON.parse(String(init?.body)).fen),
    } as Response));
    vi.stubGlobal('fetch', fetchMock);
    return fetchMock;
}

function open(id: string) {
    return render(
        <MemoryRouter initialEntries={[`/learn/endgames/${id}`]}>
            <Routes><Route path="/learn/endgames/:exerciseId" element={<EndgameTrainerPage/>}/></Routes>
        </MemoryRouter>,
    );
}

afterEach(() => {
    vi.unstubAllGlobals();
    setToken(null);
});

describe('exercise data', () => {
    it('42 legal positions, for mates — the optimum is within the limit', () => {
        expect(EXERCISES).toHaveLength(42);
        for (const e of EXERCISES) {
            const game = new Chess(e.fen);
            expect(game.isGameOver(), e.id).toBe(false);
            expect(game.turn()).toBe(e.side === 'white' ? 'w' : 'b');
            if (e.goal === 'mate') expect(e.optimum! <= e.limit, e.id).toBe(true);
        }
    });

    it('the catalogue: every exercise once, in its subsection - the must-know stages, more exercises by goal, the studies', () => {
        render(<MemoryRouter><EndgamesPage/></MemoryRouter>);
        const cards = screen.getAllByTestId(/^endgame-/);
        expect(cards).toHaveLength(42);
        expect(new Set(cards.map((card) => card.dataset.testid)).size).toBe(42);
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
        vi.stubGlobal('fetch', vi.fn(async () => ({
            ok: true, status: 200,
            json: async () => [{lesson_id: 'endgame-lucena', step: 0, steps_total: 1, completed: true, exam_score: null, exam_total: null}],
        } as Response)));
        render(<MemoryRouter><EndgamesPage/></MemoryRouter>);
        const card = screen.getByTestId('endgame-lucena');
        expect(await within(card).findByText('Completed')).toBeInTheDocument();
        expect(within(card).getByTestId('position-card-action')).toHaveTextContent('Go through again');
        expect(screen.getByTestId('must-know-2')).toHaveTextContent('Stage 2: mastered 1 of 9');
        expect(within(screen.getByTestId('endgame-philidor')).getByTestId('position-card-action')).toHaveTextContent('Start');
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
