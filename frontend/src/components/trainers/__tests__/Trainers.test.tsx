// Trainers (tasks 19.1, 16.5): going through "Quiet path" by the solution, "Double strike" with a timer, the page and records.

import {act, fireEvent, render, screen, within} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {Chess} from 'chess.js';
import {setToken} from '../../../services/authToken';
import {starsSolution} from '../../../content/basics/rules';
import {forkLevel, knightTargets, pathLevel} from '../../../trainers/vision';
import {ForkGame, PathGame, ROUNDS, TailGame} from '../VisionGames';
import {legalMoves, newGame} from '../../../trainers/tail';
import {TrainerPage, TrainersPage} from '../TrainersPage';
import {TRAINER_GROUPS} from '../trainerPreviews';
import {TRAINER_IDS} from '../../../services/trainers';
import {playMove} from '../../../test/boardMoves';

const cell = (name: string) => document.querySelector(`[data-square="${name}"]`) as HTMLElement;

beforeEach(() => vi.useFakeTimers({shouldAdvanceTime: true}));
afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    setToken(null);
});

describe('Quiet path', () => {
    it('five positions by the shortest path — 500 points without mistakes', async () => {
        const onFinish = vi.fn();
        render(<PathGame kind="quiet" level={2} seed={11} onFinish={onFinish}/>);
        for (let round = 0; round < ROUNDS; round++) {
            const level = pathLevel('quiet', 2, 11 + round);
            const solution = starsSolution({fen: level.fen, hero: level.hero, stars: [level.target]})!;
            for (const uci of solution.path) await playMove(uci.slice(0, 2), uci.slice(2, 4));
            await act(async () => {
                vi.advanceTimersByTime(500);
            });
        }
        expect(onFinish).toHaveBeenCalledWith(500, 0);
    });

    it('a king move instead of your own piece — an error and a hint', async () => {
        const level = pathLevel('quiet', 1, 3);
        const game = new Chess(level.fen);
        const kingMove = game.moves({verbose: true}).find((m) => m.piece === 'k')!;
        render(<PathGame kind="quiet" level={1} seed={3} onFinish={vi.fn()}/>);
        await playMove(kingMove.from, kingMove.to);
        expect(screen.getByTestId('path-feedback')).toHaveTextContent('only your piece moves');
        expect(screen.getByTestId('path-progress')).toHaveTextContent('0 moves');
    });
});

describe('Double strike', () => {
    it('the right square — the next position, a wrong one — an error; by time — the result', async () => {
        const onFinish = vi.fn();
        render(<ForkGame level={2} seed={5} onFinish={onFinish}/>);
        const first = forkLevel(2, 5);
        fireEvent.click(cell(first.answers[0]));
        expect(screen.getByTestId('fork-solved')).toHaveTextContent('Found: 1');
        const second = forkLevel(2, 6);
        const wrong = knightTargets(second.knight).find((s) => !second.answers.includes(s))
            ?? ['a1', 'h8', 'a8'].find((s) => !second.answers.includes(s))!;
        fireEvent.click(cell(wrong));
        expect(screen.getByTestId('fork-feedback')).toBeInTheDocument();
        await act(async () => {
            vi.advanceTimersByTime(61_000);
        });
        expect(onFinish).toHaveBeenCalledWith(10, 1);
    });
});

/** A trainer's history as src/api/trainers.py builds it. */
const HISTORY = {results: [100, 300].map((score, i) => ({level: 1, score, time_ms: 30000, mistakes: 0,
    created_at: `2026-12-1${i}T10:00:00+00:00`}))};

describe('trainers page', () => {
    it('a list with records and saving the result', async () => {
        setToken('jwt');
        vi.stubGlobal('fetch', vi.fn(async (url: string) => ({
            ok: true, status: 200,
            json: async () => (String(url).endsWith('/records')
                ? {records: {quiet_path: {best: 450, max_level: 3, attempts: 4}}}
                : HISTORY),
        } as Response)));
        render(<MemoryRouter initialEntries={['/train']}><Routes><Route path="/train" element={<TrainersPage/>}/></Routes></MemoryRouter>);
        expect(await screen.findByText('Record 450 · up to level 3')).toBeInTheDocument();
        expect(screen.getByTestId('trainer-double_strike')).toHaveAttribute('href', '/train/double_strike');
    });

    it('broken records are left out and the list of trainers stays (task 48.16)', async () => {
        setToken('jwt');
        vi.stubGlobal('fetch', vi.fn(async (url: string) => ({
            ok: true, status: 200,
            json: async () => (String(url).endsWith('/records') ? {records: {quiet_path: {best: '450'}}} : HISTORY),
        } as Response)));
        render(<MemoryRouter initialEntries={['/train']}><Routes><Route path="/train" element={<TrainersPage/>}/></Routes></MemoryRouter>);
        expect(await screen.findByTestId('trainer-quiet_path')).toBeInTheDocument();
        await act(async () => {});
        expect(screen.queryByText(/Record/)).toBeNull();
    });

    it('the sections come first, then the drills under their own heading (visual step 19)', () => {
        render(<MemoryRouter initialEntries={['/train']}><Routes><Route path="/train" element={<TrainersPage/>}/></Routes></MemoryRouter>);
        const sections = ['programs', 'exam', 'repertoire', 'chess960', 'mini-games'].map((id) => screen.getByTestId(`trainer-${id}`));
        expect(sections.map((link) => link.getAttribute('href'))).toEqual(['/programs', '/exam', '/repertoire', '/play/960', '/train/games']);
        // Two to a row from a phone up, each compact there: title and the start of its description (visual step 19).
        for (const link of sections) expect(link).toHaveClass('p-3', 'sm:p-4');
        expect(sections[0].parentElement).toHaveClass('grid-cols-2');
        const heading = screen.getByRole('heading', {level: 2, name: 'Board vision drills'});
        // The workout card stands right under the page title, so its title is a second-level heading too.
        expect(within(screen.getByTestId('trainer-workout')).getByRole('heading', {level: 2, name: 'Daily workout'})).toBeInTheDocument();
        // Every section precedes the heading, every drill follows it.
        for (const link of sections) expect(link.compareDocumentPosition(heading) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        expect(heading.compareDocumentPosition(screen.getByTestId('trainer-quiet_path')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    });

    it('the drills stand in their groups as position cards: a preview of their kind or their emblem (task 48.31)', async () => {
        render(<MemoryRouter initialEntries={['/train']}><Routes><Route path="/train" element={<TrainersPage/>}/></Routes></MemoryRouter>);
        const drills = screen.getByTestId('trainers-drills');
        const groups = TRAINER_GROUPS.map((group) => within(drills).getByTestId(`trainers-group-${group.id}`));
        expect(groups.map((group) => within(group).getByRole('heading', {level: 3}).textContent))
            .toEqual(['How pieces move and strike', 'Coordinates', 'Memory and blindfold play', 'Calculation', 'Evaluation and plans']);
        // Each group holds exactly its drills, in order, each card one link to the drill's page with the Start label.
        TRAINER_GROUPS.forEach((group, i) => {
            const cards = within(groups[i]).getAllByRole('link');
            expect(cards.map((card) => card.getAttribute('data-testid'))).toEqual(group.trainers.map((id) => `trainer-${id}`));
        });
        for (const id of TRAINER_IDS) {
            const card = screen.getByTestId(`trainer-${id}`);
            expect(card).toHaveAttribute('href', `/train/${id}`);
            expect(within(card).getByRole('heading', {level: 4})).toBeInTheDocument();
            expect(within(card).getByTestId('position-card-action')).toHaveTextContent('Start');
        }
        // A generated drill shows its position at once, with its board's own mark (the path's target star).
        const path = screen.getByTestId('trainer-quiet_path');
        expect(within(path).getByTestId('mini-diagram')).toBeInTheDocument();
        expect(within(path).getAllByTestId(/^mini-diagram-star-/)).toHaveLength(1);
        // A drill without a board shows its emblem in the diagram's place.
        expect(within(screen.getByTestId('trainer-coord_color')).getByTestId('diagram-slot').querySelector('svg')).not.toBeNull();
        // A drill built from the master games keeps the place empty until the visit's game arrives, then shows a position.
        const checks = screen.getByTestId('trainer-calc_checks');
        expect(within(checks).getByTestId('diagram-slot')).toBeEmptyDOMElement();
        expect(await within(checks).findByTestId('mini-diagram')).toBeInTheDocument();
        expect(within(checks).queryByTestId('diagram-slot')).toBeNull();
    });

    it('a trainer page: a chart and a start; an unknown one — a message', async () => {
        setToken('jwt');
        vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => (HISTORY)} as Response)));
        const view = render(<MemoryRouter initialEntries={['/train/knight_route']}><Routes><Route path="/train/:trainerId" element={<TrainerPage/>}/></Routes></MemoryRouter>);
        expect(await screen.findByTestId('trainer-chart')).toBeInTheDocument();
        fireEvent.click(screen.getByTestId('trainer-start'));
        expect(screen.getByTestId('path-game-knight')).toBeInTheDocument();
        view.unmount();
        render(<MemoryRouter initialEntries={['/train/nope']}><Routes><Route path="/train/:trainerId" element={<TrainerPage/>}/></Routes></MemoryRouter>);
        expect(screen.getByText('There is no such trainer.')).toBeInTheDocument();
    });

    it('coordinates: settings instead of a level, the result goes with the level of those settings', async () => {
        vi.useFakeTimers({shouldAdvanceTime: true});
        setToken('jwt');
        const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => ({ok: true, status: 200, json: async () => ({results: [], record: true, best: 0})} as Response));
        vi.stubGlobal('fetch', fetchMock);
        render(<MemoryRouter initialEntries={['/train/coord_color']}><Routes><Route path="/train/:trainerId" element={<TrainerPage/>}/></Routes></MemoryRouter>);
        expect(screen.queryByTestId('trainer-level')).toBeNull();
        fireEvent.click(screen.getByTestId('coord-side-black'));
        fireEvent.click(screen.getByTestId('coord-seconds-60'));
        fireEvent.click(screen.getByTestId('trainer-start'));
        expect(screen.getByTestId('coord-game')).toBeInTheDocument();
        await act(async () => {
            vi.advanceTimersByTime(61_000);
        });
        const post = fetchMock.mock.calls.find(([, init]) => init?.method === 'POST')!;
        expect(JSON.parse(String(post[1]!.body))).toMatchObject({trainer: 'coord_color', level: 6, score: 0});
        vi.useRealTimers();
    });
});

describe('Tail', () => {
    it('a click on an allowed square moves the head, on a forbidden one — an error; "Finish" hands in the result', () => {
        const onFinish = vi.fn();
        render(<TailGame level={1} seed={4} onFinish={onFinish}/>);
        const start = newGame(1, 4);
        const [target] = legalMoves(start);
        const blocked = ['a1', 'h8', 'a8', 'h1'].find((s) => !legalMoves(start).includes(s) && s !== start.head)!;
        fireEvent.click(cell(blocked));
        expect(screen.getByTestId('tail-game')).toHaveTextContent('mistakes: 1');
        fireEvent.click(cell(target));
        expect(cell(target).querySelector('img')).not.toBeNull();
        fireEvent.click(screen.getByRole('button', {name: 'Finish'}));
        expect(onFinish).toHaveBeenCalledWith(target === start.food ? 10 : 0, 1);
    });
});
