// The mating-technique trainer (task 48.26): the pools of content/matingTechnique.json (legal, the right side to move,
// the optimum within the limit), a new setup each time (pickPosition / remember), the computer level sent with every
// lookup and remembered, the 50-move rule shown but not ending the game. The tables are mocked.

import {fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {Chess} from 'chess.js';
import {MatingTechniquePage, MatingTrainerPage} from '../MatingTechnique';
import {EndgamePlay} from '../../learn/EndgameTrainer';
import {exerciseOf, MATING_CLASS_NAMES, MATING_CLASSES, MATING_GROUPS, moveLimit, pickPosition, RECENT, remember} from '../../../content/matingTechnique';
import type {MatingClass} from '../../../content/matingTechnique';
import {playMove} from '../../../test/boardMoves';

/** Least positions a class's pool has - a new setup each time needs a choice. */
const LEAST_POOL = 20;
/** The exotic classes have smaller pools: their wins are rare among random placements. */
const LEAST_EXOTIC_POOL = 12;

function stubProbe(answer: (body: Record<string, unknown>) => unknown) {
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => ({
        ok: true, status: 200, json: async () => answer(JSON.parse(String(init?.body))),
    } as Response));
    vi.stubGlobal('fetch', fetchMock);
    return fetchMock;
}

const sentBody = (fetchMock: ReturnType<typeof stubProbe>, call = 0) =>
    JSON.parse(String((fetchMock.mock.calls[call] as unknown as [string, RequestInit])[1].body)) as Record<string, unknown>;

beforeEach(() => localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

describe('the pools', () => {
    it('every class: a section, a large pool of distinct legal positions with the player to move', () => {
        expect(MATING_CLASSES.length).toBeGreaterThanOrEqual(24);
        const fens = new Set<string>();
        for (const cls of MATING_CLASSES) {
            expect(MATING_GROUPS, cls.id).toContain(cls.group);
            expect(cls.positions.length, cls.id).toBeGreaterThanOrEqual(cls.group === 'beyondFifty' ? LEAST_EXOTIC_POOL : LEAST_POOL);
            for (const [fen, optimum] of cls.positions) {
                const game = new Chess(fen);
                expect(game.isGameOver(), fen).toBe(false);
                expect(game.turn(), fen).toBe(cls.side === 'white' ? 'w' : 'b');
                expect(fens.has(fen), fen).toBe(false);
                fens.add(fen);
                if (cls.goal === 'mate') expect(optimum > 0 && optimum < moveLimit(cls, optimum), fen).toBe(true);
            }
        }
    });

    it('every section has classes; the exotic ones need more than 50 moves to mate in some setups', () => {
        for (const group of MATING_GROUPS) expect(MATING_CLASSES.some((cls) => cls.group === group), group).toBe(true);
        for (const id of ['knnkp', 'kbbkn']) {
            const cls = MATING_CLASSES.find((c) => c.id === id)!;
            expect(Math.max(...cls.positions.map(([, optimum]) => optimum)), id).toBeGreaterThan(50);
        }
    });

    it('every class, and no other, has a name in both languages', () => {
        expect(Object.keys(MATING_CLASS_NAMES).sort()).toEqual(MATING_CLASSES.map((cls) => cls.id).sort());
        for (const [id, name] of Object.entries(MATING_CLASS_NAMES)) {
            expect(name.en.trim(), id).not.toBe('');
            expect(name.uk.trim(), id).not.toBe('');
        }
    });
});

describe('a new setup each time', () => {
    const cls: MatingClass = {id: 'test', group: 'basic', goal: 'mate', side: 'white',
        positions: Array.from({length: 12}, (_, i) => [`fen-${i}`, 10] as [string, number])};

    it('the latest positions are not offered again while others are left', () => {
        const recent = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9];
        for (const draw of [0, 0.5, 0.999]) expect([10, 11]).toContain(pickPosition(cls, recent, () => draw));
        // All seen: any position again.
        expect(pickPosition(cls, Array.from({length: 12}, (_, i) => i), () => 0)).toBe(0);
    });

    it('the memory keeps the last RECENT, the newest last, without repeats', () => {
        let recent: number[] = [];
        for (let i = 0; i < RECENT + 3; i++) recent = remember(recent, i);
        expect(recent).toHaveLength(RECENT);
        expect(recent.at(-1)).toBe(RECENT + 2);
        expect(remember([1, 2, 3], 1)).toEqual([2, 3, 1]);
    });

    it('limits: a mate gets spare moves over the optimum, a hold its fixed length', () => {
        expect(moveLimit(cls, 10)).toBe(16);
        expect(moveLimit(cls, 40)).toBe(60);
        expect(exerciseOf({...cls, goal: 'draw'}, 0)).toMatchObject({goal: 'draw', optimum: null, limit: 25});
    });

    it('the trainer page deals a setup and "New setup" deals another one', () => {
        const kq = MATING_CLASSES.find((c) => c.id === 'kq')!;
        render(
            <MemoryRouter initialEntries={['/train/mating/kq']}>
                <Routes><Route path="/train/mating/:classId" element={<MatingTrainerPage/>}/></Routes>
            </MemoryRouter>,
        );
        const first = screen.getByTestId('mating-setup').textContent;
        fireEvent.click(screen.getByTestId('mating-new-setup'));
        expect(screen.getByTestId('mating-setup').textContent).not.toBe(first);
        const seen = JSON.parse(localStorage.getItem('regence.mating.recent.kq') ?? '[]') as number[];
        expect(seen).toHaveLength(2);
        expect(screen.getByTestId('mating-setup')).toHaveTextContent(`of ${kq.positions.length}`);
    });

    it('the list page shows every class by section', () => {
        render(<MemoryRouter><MatingTechniquePage/></MemoryRouter>);
        for (const cls of MATING_CLASSES) expect(screen.getByTestId(`mating-${cls.id}`)).toBeInTheDocument();
        expect(screen.getByTestId('mating-knnkp')).toHaveTextContent('Two knights against a pawn');
    });
});

describe('the computer level and the 50-move rule', () => {
    const exercise = {id: 'mating_kq', fen: '8/8/8/4k3/8/8/8/KQ6 w - - 98 80', goal: 'mate' as const, limit: 30, optimum: 9,
        side: 'white' as const};

    it('the chosen level and the rule left out go with the lookup; the level is remembered', async () => {
        const fetchMock = stubProbe(() => ({category: 'loss', dtm: -16, dtz: -16, source: 'tablebase',
            best: {uci: 'e5e4', san: 'Ke4', category: 'win', dtm: 15, dtz: 15}}));
        render(<MemoryRouter><EndgamePlay exercise={exercise} ignoreFifty levelKey="test.level" defaultLevel="club" onSolved={() => {}}/></MemoryRouter>);
        expect(screen.getByTestId('endgame-level-club')).toHaveAttribute('aria-pressed', 'true');
        fireEvent.click(screen.getByTestId('endgame-level-novice'));
        expect(localStorage.getItem('test.level')).toBe('novice');
        await playMove('b1', 'f1');
        expect(await screen.findByTestId('endgame-moves')).toHaveTextContent('Moves: 1');
        expect(sentBody(fetchMock)).toMatchObject({level: 'novice', ignore_fifty: true});
    });

    it('past 50 moves without a capture or a pawn move a note shows and the game goes on', async () => {
        stubProbe(() => ({category: 'loss', dtm: -16, dtz: -16, source: 'tablebase',
            best: {uci: 'e5e4', san: 'Ke4', category: 'win', dtm: 15, dtz: 15}}));
        render(<MemoryRouter><EndgamePlay exercise={exercise} ignoreFifty levelKey="test.level" defaultLevel="club" onSolved={() => {}}/></MemoryRouter>);
        expect(screen.getByTestId('endgame-fifty')).toHaveTextContent('49 of 50');
        expect(screen.queryByTestId('endgame-fifty-note')).toBeNull();
        await playMove('b1', 'f1');
        expect(await screen.findByTestId('endgame-fifty-note')).toHaveTextContent('Past 50 moves');
        expect(screen.queryByTestId('endgame-result')).toBeNull();
    });
});
