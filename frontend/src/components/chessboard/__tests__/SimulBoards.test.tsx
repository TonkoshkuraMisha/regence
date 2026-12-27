// A simul's other boards beside the main board (task 48.36): polled while the simul runs. Cold audit 27.12 (task 39.200):
// an answer slower than the poll is still shown when it is the newest so far (requiring the latest read froze the list),
// an older one is not, and a first read that fails is tried again instead of leaving the panel away for good. Time is a
// test input (fake timers); the simul service is replaced.
import {act, render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import type {SimulView} from '../../../services/simuls';
import {SimulBoards} from '../SimulBoards';
import {SIMUL_BOARDS_POLL_MS} from '../simulBoardRules';

const get = vi.fn<(id: number) => Promise<SimulView>>();
vi.mock('../../../services/simuls', () => ({simulsApi: {get: (id: number) => get(id)}}));

const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
const view = (opponent: string): SimulView => ({
    id: 4, host: 'host', host_color: 'white', max_boards: 2, players: 1, status: 'running', is_host: false, joined: true,
    entrants: [], score: 0, finished_boards: 0, my_game_id: 11,
    boards: [{game_id: 11, opponent, fen: START, turn: 'white', status: 'active', result: null}],
});

function show() {
    return render(<MemoryRouter>
        <SimulBoards simulId={4} currentGameId={11} shownFen={START} onCurrentMoved={() => undefined}/>
    </MemoryRouter>);
}

beforeEach(() => {
    vi.useFakeTimers();
    get.mockReset();
    Object.defineProperty(document, 'hidden', {configurable: true, get: () => false});
});
afterEach(() => {
    vi.useRealTimers();
    delete (document as {hidden?: boolean}).hidden;
});

describe('SimulBoards: reads slower than the poll and a failed first read (task 39.200)', () => {
    it('each answer newer than the shown one is shown although a later read was already asked; an older one is not', async () => {
        const pending: Array<(value: SimulView) => void> = [];
        get.mockImplementation(() => new Promise((resolve) => pending.push(resolve)));
        show();
        await act(async () => {
            pending[0](view('first'));
            await vi.advanceTimersByTimeAsync(0);
        });
        expect(screen.getByText('first')).toBeInTheDocument();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(SIMUL_BOARDS_POLL_MS * 2);    // two more reads, both still unanswered
        });
        expect(pending).toHaveLength(3);
        await act(async () => {
            pending[1](view('second'));                     // answered after the third was asked
            await vi.advanceTimersByTimeAsync(0);
        });
        expect(screen.getByText('second')).toBeInTheDocument();
        await act(async () => {
            pending[2](view('third'));
            pending[0](view('stale'));                      // a copy of an old answer changes nothing
            await vi.advanceTimersByTimeAsync(0);
        });
        expect(screen.getByText('third')).toBeInTheDocument();
    });

    it('a failed first read is tried again: the panel appears once the server answers', async () => {
        get.mockRejectedValueOnce(new Error('offline')).mockResolvedValue(view('later'));
        show();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(0);
        });
        expect(screen.queryByTestId('simul-boards')).toBeNull();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(SIMUL_BOARDS_POLL_MS);
        });
        expect(screen.getByText('later')).toBeInTheDocument();
    });
});
