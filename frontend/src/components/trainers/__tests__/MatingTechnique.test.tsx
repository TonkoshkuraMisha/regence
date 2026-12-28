// The mating-technique trainer (task 48.26): the pools of content/matingTechnique.json (legal, the right side to move,
// the optimum within the limit), a new setup each time (pickPosition / remember), the list's cards that preview a setup
// and open it (task 48.31, the "setup" URL parameter), the computer level sent with every lookup and remembered, the
// 50-move rule shown but not ending the game. The tables are mocked.

import {fireEvent, render, screen, within} from '@testing-library/react';
import {MemoryRouter, Route, Routes, useLocation} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {Chess} from 'chess.js';
import {MatingTechniquePage, MatingTrainerPage, requestedSetup} from '../MatingTechnique';
import {EndgamePlay} from '../../learn/EndgameTrainer';
import {exerciseOf, MATING_CLASS_NAMES, MATING_CLASSES, MATING_GROUPS, moveLimit, pickPosition, RECENT, remember} from '../../../content/matingTechnique';
import type {MatingClass} from '../../../content/matingTechnique';
import {playMove} from '../../../test/boardMoves';
import {setToken} from '../../../services/authToken';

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
afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    setToken(null);
});

/** The occupied squares of a mini diagram, in its order (from the top left corner as shown). */
const shownPieces = (diagram: HTMLElement) => Array.from(diagram.children).map((square) => square.querySelector('img') !== null);
/** The occupied squares of a position from the given side, in the same order. */
const piecesFrom = (fen: string, side: 'white' | 'black') => {
    const fromWhite = new Chess(fen).board().flat().map((piece) => piece !== null);
    return side === 'white' ? fromWhite : fromWhite.reverse();
};

/** The current address, shown for the test to read. */
function ShowLocation() {
    const location = useLocation();
    return <span data-testid="location">{location.pathname + location.search}</span>;
}

function renderClassPage(address: string) {
    return render(
        <MemoryRouter initialEntries={[address]}>
            <Routes><Route path="/train/mating/:classId" element={<><MatingTrainerPage/><ShowLocation/></>}/></Routes>
        </MemoryRouter>,
    );
}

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
        // The main board hides the back bar, so the way back to the list stands in the board's left column (task 48.40).
        expect(within(screen.getByTestId('main-board-left')).getByTestId('back-link')).toHaveAttribute('href', '/train/mating');
    });

    it('the list page: every class a card in its section, previewing a fresh setup from the player\'s side and opening it', () => {
        vi.spyOn(Math, 'random').mockReturnValue(0);   // the first fresh setup of each pool
        localStorage.setItem('regence.mating.recent.kq', JSON.stringify([0]));   // played lately: not previewed again
        render(<MemoryRouter><MatingTechniquePage/></MemoryRouter>);
        for (const group of MATING_GROUPS) {
            const section = screen.getByTestId(`mating-group-${group}`);
            for (const cls of MATING_CLASSES.filter((c) => c.group === group)) {
                expect(within(section).getByTestId(`mating-${cls.id}`)).toBeInTheDocument();
            }
        }
        const kq = MATING_CLASSES.find((c) => c.id === 'kq')!;
        const card = screen.getByTestId('mating-kq');
        expect(card).toHaveAttribute('href', '/train/mating/kq?setup=2');
        expect(within(card).getByTestId('position-card-caption')).toHaveTextContent(`Setup 2 of ${kq.positions.length}`);
        expect(shownPieces(within(card).getByTestId('mini-diagram'))).toEqual(piecesFrom(kq.positions[1][0], 'white'));
        expect(card).toHaveTextContent(`Playing White, deliver mate within ${exerciseOf(kq, 1).limit} moves.`);
        expect(within(card).getByTestId('position-card-action')).toHaveTextContent('Start');
        expect(screen.getByTestId('mating-kp')).toHaveAttribute('href', '/train/mating/kp?setup=1');
        expect(screen.getByTestId('mating-knnkp')).toHaveTextContent('Two knights against a pawn');
        const hold = MATING_CLASSES.find((c) => c.id === 'hold_kpk')!;
        const holdDiagram = within(screen.getByTestId('mating-hold_kpk')).getByTestId('mini-diagram');
        expect(holdDiagram).toHaveAttribute('data-orientation', 'black');
        expect(shownPieces(holdDiagram)).toEqual(piecesFrom(hold.positions[0][0], 'black'));
    });

    it('a solved class is marked Completed, offers to go through it again and counts in its section\'s bar', async () => {
        setToken('jwt');
        vi.stubGlobal('fetch', vi.fn(async () => ({
            ok: true, status: 200,
            json: async () => [{lesson_id: 'endgame-mating-kq', step: 0, steps_total: 1, completed: true, exam_score: null, exam_total: null}],
        } as Response)));
        render(<MemoryRouter><MatingTechniquePage/></MemoryRouter>);
        const card = screen.getByTestId('mating-kq');
        expect(await within(card).findByText('Completed')).toBeInTheDocument();
        expect(within(card).getByTestId('position-card-action')).toHaveTextContent('Go through again');
        const basic = MATING_CLASSES.filter((c) => c.group === 'basic').length;
        expect(within(screen.getByTestId('mating-group-basic')).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '1');
        expect(within(screen.getByTestId('mating-group-basic')).getByRole('progressbar')).toHaveAttribute('aria-valuemax', String(basic));
        expect(within(screen.getByTestId('mating-kp')).getByTestId('position-card-action')).toHaveTextContent('Start');
    });

    it('a class page opens the setup the address names, remembers it, and "New setup" takes the name off the address', () => {
        const kq = MATING_CLASSES.find((c) => c.id === 'kq')!;
        renderClassPage('/train/mating/kq?setup=5');
        expect(screen.getByTestId('mating-setup')).toHaveTextContent(`Setup 5 of ${kq.positions.length}`);
        expect(JSON.parse(localStorage.getItem('regence.mating.recent.kq') ?? '[]')).toEqual([4]);
        fireEvent.click(screen.getByTestId('mating-new-setup'));
        expect(screen.getByTestId('mating-setup')).not.toHaveTextContent(`Setup 5 of ${kq.positions.length}`);
        expect(screen.getByTestId('location')).toHaveTextContent(/^\/train\/mating\/kq$/);
    });

    it('an address that names no setup of the class deals a fresh one', () => {
        vi.spyOn(Math, 'random').mockReturnValue(0);
        localStorage.setItem('regence.mating.recent.kq', JSON.stringify([0]));
        renderClassPage('/train/mating/kq?setup=999');
        expect(screen.getByTestId('mating-setup')).toHaveTextContent('Setup 2 of');
    });

    it('the address names a setup by its number in the pool; anything else is no request', () => {
        const cls = MATING_CLASSES[0];
        const size = cls.positions.length;
        expect(requestedSetup(cls, '1')).toBe(0);
        expect(requestedSetup(cls, String(size))).toBe(size - 1);
        for (const raw of [null, '', '0', String(size + 1), '1.5', '1e1', '-1', ' 2', '2 ', 'abc']) {
            expect(requestedSetup(cls, raw), String(raw)).toBeNull();
        }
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
