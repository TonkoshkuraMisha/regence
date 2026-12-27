// --- FILE: frontend/src/components/__tests__/ChessboardPvp.test.tsx ---
// PvP and spectating games through WebSocket events: foreign events must not change the board,
// a lost game_over is restored over HTTP, a challenge returns to the lobby after a connection drop; a resignation confirmed
// after the game ended sends nothing (task 39.68).

import {Profiler} from 'react';
import {act, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {MemoryRouter, Route, Routes, useLocation} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi, type Mock} from 'vitest';
import Chessboard from '../Chessboard';
import {gameSocket} from '../../services/gameSocket';
import {soundEngine} from '../../services/soundEngine';
import {emitSocketEvent, mockFetchRouter} from '../../test/mocks';
import {setLanguage} from '../../i18n';
import {setToken} from '../../services/authToken';
import {openHuman} from '../../test/newGame';
import {boardCell} from '../../test/boardMoves';
import {setConfirmAsker} from '../../services/confirm';
import {analysisReport} from '../../test/analysisReport';

vi.mock('../../services/gameSocket', () => ({
    gameSocket: {
        connect: vi.fn(),
        setBoard: vi.fn(),
        setLiveGame: vi.fn(),
        disconnect: vi.fn(),
        isOnline: vi.fn(() => true),
        hasKeptAction: vi.fn(() => false),
        wasResentDrawOffer: vi.fn(() => false),
        send: vi.fn(),
        on: vi.fn(),
        off: vi.fn(),
    },
}));

vi.mock('../../services/soundEngine', async (importOriginal) => {
    const actual = await importOriginal<typeof import('../../services/soundEngine')>();
    return {
        ...actual,
        soundEngine: {
            play: vi.fn(),
            isMuted: vi.fn(() => false),
            toggleMute: vi.fn(() => true),
        },
    };
});

const onMock = gameSocket.on as unknown as Mock;
const sendMock = gameSocket.send as unknown as Mock;

const MATCH = {
    event: 'match_found',
    game_id: 5,
    color: 'white',
    opponent_id: 2,
    white_username: 'TestPlayer',
    white_rating: 1500,
    black_username: 'Rival',
    black_rating: 1510,
    base_time_ms: 180000,
    increment_ms: 0,
    white_time_ms: 180000,
    black_time_ms: 180000,
    fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
    pgn: '',
    state_version: 0,
};

/** The last registered handler of the event (the effect could have resubscribed). */
function emit(event: string, data: any) {
    const calls = onMock.mock.calls.filter(([name]: [string]) => name === event);
    if (calls.length === 0) {
        emitSocketEvent(onMock, event, data);
        return;
    }
    calls[calls.length - 1][1](data);
}

async function emitAct(event: string, data: any) {
    await act(async () => {
        emit(event, data);
    });
}

// Spectating starts as the board's own request (the "Viewing" page's route state): only the asking tab takes spectate_started (39.99).
function renderBoard(fetchHandlers: Record<string, () => unknown> = {}, routeState: unknown = null) {
    vi.stubGlobal('fetch', mockFetchRouter({
        '/profile/me': () => ({id: 1, username: 'TestPlayer', blitz_rating: 1500}),
        '/profile/matchmaking/queue': () => [],
        '/profile/games/live': () => [],
        '/profile/games/my-active': () => ({active: false}),
        ...fetchHandlers,
    }));
    return render(
        <MemoryRouter initialEntries={[{pathname: '/', state: routeState}]}>
            <Chessboard/>
        </MemoryRouter>,
    );
}


describe('the game-status line at a game start (task 39.25)', () => {
    it('is shown once in every committed frame, not also inside the closing "New game" window', async () => {
        vi.stubGlobal('fetch', mockFetchRouter({
            '/profile/me': () => ({id: 1, username: 'TestPlayer', blitz_rating: 1500}),
            '/profile/matchmaking/queue': () => [],
            '/profile/games/live': () => [],
            '/profile/games/my-active': () => ({active: false}),
        }));
        // Profiler's onRender runs in the commit, after the DOM changed and before effects - it sees what the browser
        // would paint before an effect closes the window.
        let most = 0;
        const count = () => {
            most = Math.max(most, document.querySelectorAll('[data-testid="pvp-game-status"]').length);
        };
        render(
            <MemoryRouter initialEntries={['/']}>
                <Profiler id="board" onRender={count}>
                    <Chessboard/>
                </Profiler>
            </MemoryRouter>,
        );
        await openHuman();   // the player waits for the opponent in the open "New game" window
        await emitAct('match_found', MATCH);
        expect(screen.queryByTestId('new-game')).toBeNull();
        expect(screen.getAllByTestId('pvp-game-status')).toHaveLength(1);
        expect(most).toBe(1);
    });
});

describe('"New game" after a finished game against a human (task 39.26)', () => {
    async function finishedGameWithMyRematchOffer() {
        localStorage.setItem('regence_new_game_who', 'human');
        renderBoard({'/profile/games/my-active': () => ({...MATCH, active: true})});
        await emitAct('match_found', MATCH);
        await emitAct('game_over', {game_id: 5, result: '1-0', reason: 'resignation'});
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: /^Rematch$/}));
        });
        sendMock.mockClear();
        await act(async () => {
            fireEvent.click(await screen.findByTestId('new-game-open'));
        });
    }
    const sent = () => sendMock.mock.calls.map(([action]) => action);

    it('offers the search, and a search first withdraws the pending rematch', async () => {
        await finishedGameWithMyRematchOffer();
        expect(screen.getAllByTestId('pvp-game-status')).toHaveLength(1);   // the column's line only
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: /Find an opponent/}));
        });
        expect(sendMock).toHaveBeenCalledWith('decline_rematch', {game_id: 5});
        expect(sent().indexOf('decline_rematch')).toBeLessThan(sent().indexOf('join_queue'));
    });

    it('a link for a friend first withdraws the pending rematch too', async () => {
        await finishedGameWithMyRematchOffer();
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: /With a friend/}));
        });
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: /Generate and copy the link/}));
        });
        expect(sendMock).toHaveBeenCalledWith('decline_rematch', {game_id: 5});
        expect(sent().indexOf('decline_rematch')).toBeLessThan(sent().indexOf('create_invite'));
    });

    it("the opponent's pending rematch offer is declined by a new search too", async () => {
        localStorage.setItem('regence_new_game_who', 'human');
        renderBoard({'/profile/games/my-active': () => ({...MATCH, active: true})});
        await emitAct('match_found', MATCH);
        await emitAct('game_over', {game_id: 5, result: '1-0', reason: 'resignation'});
        await emitAct('rematch_offered', {game_id: 5, player_id: 2});
        sendMock.mockClear();
        await act(async () => {
            fireEvent.click(await screen.findByTestId('new-game-open'));
        });
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: /Find an opponent/}));
        });
        expect(sendMock).toHaveBeenCalledWith('decline_rematch', {game_id: 5});
        expect(sent().indexOf('decline_rematch')).toBeLessThan(sent().indexOf('join_queue'));
    });

    it('the search leaves the finished game, and the next match_found starts the new one cleanly', async () => {
        await finishedGameWithMyRematchOffer();
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: /Find an opponent/}));
        });
        expect(screen.queryByText('Game over (1-0)')).toBeNull();
        expect(screen.queryAllByTestId('pvp-game-status')).toHaveLength(0);   // no game on the board while searching
        await emitAct('match_found', {...MATCH, game_id: 6});
        expect(screen.getAllByTestId('pvp-game-status')).toHaveLength(1);
        expect(screen.getByText('Rated game in progress')).toBeInTheDocument();
    });

    it('closing the window without starting keeps the finished game and its rematch', async () => {
        await finishedGameWithMyRematchOffer();
        fireEvent.keyDown(window, {key: 'Escape'});
        expect(screen.queryByTestId('new-game')).toBeNull();
        expect(sent()).not.toContain('decline_rematch');
        expect(screen.getByText('Game over (1-0)')).toBeInTheDocument();
    });
});

beforeEach(() => {
    setToken('test-token');
    onMock.mockClear();
    sendMock.mockClear();
    vi.useFakeTimers({shouldAdvanceTime: true});
});

afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    localStorage.clear();
});

describe('events of another game', () => {
    it('a move and the result of another game do not change the board and do not finish the current one', async () => {
        renderBoard({'/profile/games/my-active': () => ({...MATCH, active: true})});
        await emitAct('match_found', MATCH);

        await emitAct('move_made', {game_id: 7, state_version: 1, pgn: '1. d4', san: 'd4', game_over: false});
        expect(screen.queryByText('d4')).not.toBeInTheDocument();

        await emitAct('game_over', {game_id: 7, result: '0-1', reason: 'resignation'});
        expect(screen.queryByText(/Game over/)).not.toBeInTheDocument();

        await emitAct('move_made', {game_id: 5, state_version: 1, pgn: '1. e4', san: 'e4', game_over: false});
        expect(screen.getByText('e4')).toBeInTheDocument();
    });

    it('the result of one\'s own game is shown together with the reason', async () => {
        renderBoard({'/profile/games/my-active': () => ({...MATCH, active: true})});
        await emitAct('match_found', MATCH);
        await emitAct('game_over', {game_id: 5, result: '1-0', reason: 'resignation', white_delta: 8, black_delta: -8});

        expect(screen.getByText('Game over. Result: 1-0 (resignation)')).toBeInTheDocument();
    });
});

describe('a resignation confirmed after the game ended (task 39.68)', () => {
    afterEach(() => setConfirmAsker(null));

    async function askToResign(): Promise<(yes: boolean) => void> {
        let answer: (yes: boolean) => void = () => undefined;
        setConfirmAsker(() => new Promise<boolean>((resolve) => { answer = resolve; }));
        // Two moves played: before them the button is "Abort", not "Resign".
        const played = {...MATCH, pgn: '1. e4 e5', fen: 'rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2',
            state_version: 2};
        renderBoard({'/profile/games/my-active': () => ({...played, active: true})});
        await emitAct('match_found', played);
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: 'Resign'}));
        });
        return answer;
    }

    it('game_over arrives while the question is open: "Yes" sends no resign and the result stays', async () => {
        const answer = await askToResign();
        await emitAct('game_over', {game_id: 5, result: '1-0', reason: 'timeout'});
        await act(async () => answer(true));
        expect(sendMock.mock.calls.filter(([name]) => name === 'resign')).toEqual([]);
        expect(screen.getByText('Game over. Result: 1-0 (time ran out)')).toBeInTheDocument();
    });

    it('the game still runs: "Yes" resigns it', async () => {
        const answer = await askToResign();
        await act(async () => answer(true));
        expect(sendMock).toHaveBeenCalledWith('resign', {game_id: 5});
    });
});

describe('the pieces on the board have names (task 45.19, E-13)', () => {
    it('a piece\'s picture is named in words for a screen reader, not "wp"', async () => {
        renderBoard({'/profile/games/my-active': () => ({...MATCH, active: true})});
        await emitAct('match_found', MATCH);
        expect(screen.getAllByAltText('white pawn')).toHaveLength(8);
        expect(screen.getAllByAltText('black knight')).toHaveLength(2);
        expect(screen.queryByAltText('wp')).toBeNull();
        // The code stays on the image for machines (the end-to-end helper reads the position from it).
        expect(document.querySelectorAll('img[data-piece="wp"]')).toHaveLength(8);
    });
});

describe('draw offer', () => {
    it('is restored from the game snapshot and cleared by a reply move', async () => {
        const snapshot = {...MATCH, pgn: '1. e4 e5', state_version: 2, draw_offer_from: 2};
        renderBoard({'/profile/games/my-active': () => ({...snapshot, active: true})});
        await emitAct('match_found', snapshot);

        expect(screen.getByText('Your opponent offers a draw.')).toBeInTheDocument();
        expect(screen.getByRole('button', {name: 'Accept'})).toBeInTheDocument();

        // The player (White) replies with a move — the offer is declined, the buttons disappear.
        await emitAct('move_made', {game_id: 5, state_version: 3, pgn: '1. e4 e5 2. Nf3', san: 'Nf3', game_over: false});
        expect(screen.queryByText('Your opponent offers a draw.')).not.toBeInTheDocument();
    });
});

describe('berserk in an arena game (33.3)', () => {
    const ARENA_MATCH = {...MATCH, increment_ms: 2000, arena_id: 3, berserk_allowed: true, white_berserk: false,
        black_berserk: false};
    const BERSERK = {game_id: 5, color: 'white', white_time_ms: 90000, black_time_ms: 180000, berserk_allowed: true,
        white_berserk: true, black_berserk: false};

    it('the button before the first move sends the action; the event marks the player and removes the button', async () => {
        renderBoard({'/profile/games/my-active': () => ({...ARENA_MATCH, active: true})});
        await emitAct('match_found', ARENA_MATCH);
        expect(screen.queryByTestId('berserk-mark')).toBeNull();

        fireEvent.click(screen.getByTestId('berserk-button'));
        expect(sendMock).toHaveBeenCalledWith('berserk', {game_id: 5});

        await emitAct('berserk', BERSERK);
        expect(screen.queryByTestId('berserk-button')).toBeNull();
        expect(screen.getAllByTestId('berserk-mark')).toHaveLength(1);
        expect(screen.getByRole('img', {name: 'Berserk: half the time, no increment'})).toBeInTheDocument();
    });

    it('the opponent\'s berserk is visible and one\'s own button stays; after one\'s own first move it is gone', async () => {
        renderBoard({'/profile/games/my-active': () => ({...ARENA_MATCH, active: true})});
        await emitAct('match_found', ARENA_MATCH);
        await emitAct('berserk', {...BERSERK, color: 'black', white_time_ms: 180000, black_time_ms: 90000,
            white_berserk: false, black_berserk: true});
        expect(screen.getAllByTestId('berserk-mark')).toHaveLength(1);
        expect(screen.getByTestId('berserk-button')).toBeInTheDocument();

        await emitAct('move_made', {game_id: 5, state_version: 1, pgn: '1. e4', san: 'e4', game_over: false});
        expect(screen.queryByTestId('berserk-button')).toBeNull();
        expect(screen.getAllByTestId('berserk-mark')).toHaveLength(1);
    });

    it('Black can play berserk after White\'s first move; in an ordinary game there is no button', async () => {
        const asBlack = {...ARENA_MATCH, color: 'black', opponent_id: 1, white_username: 'Rival',
            black_username: 'TestPlayer', pgn: '1. e4', state_version: 1};
        const view = renderBoard({'/profile/games/my-active': () => ({...asBlack, active: true})});
        await emitAct('match_found', asBlack);
        expect(screen.getByTestId('berserk-button')).toBeInTheDocument();
        view.unmount();

        renderBoard({'/profile/games/my-active': () => ({...MATCH, active: true})});
        await emitAct('match_found', MATCH);
        expect(screen.queryByTestId('berserk-button')).toBeNull();
    });

    it('a foreign berserk event and a snapshot of the same game without berserk fields change nothing', async () => {
        renderBoard({'/profile/games/my-active': () => ({...MATCH, active: true})});
        await emitAct('match_found', ARENA_MATCH);
        await emitAct('berserk', {...BERSERK, game_id: 7});
        expect(screen.queryByTestId('berserk-mark')).toBeNull();

        await emitAct('berserk', BERSERK);
        // The my-active poll returns a snapshot without berserk fields — the mark stays.
        await act(async () => {
            await vi.advanceTimersByTimeAsync(3500);
        });
        expect(screen.getAllByTestId('berserk-mark')).toHaveLength(1);
    });
});

describe('a lost game_over', () => {
    it('a game that is no longer on the server finishes by the HTTP result', async () => {
        renderBoard({
            '/profile/games/5/summary': () => ({
                game_id: 5, status: 'COMPLETED', result: '0-1', termination: 'timeout',
                white_delta: -8, black_delta: 8,
            }),
        });
        await emitAct('match_found', MATCH);

        // The my-active poll every 1.5 s answers "no active game" twice in a row.
        await act(async () => {
            await vi.advanceTimersByTimeAsync(5000);
        });

        await waitFor(() => {
            expect(screen.getByText('Game over. Result: 0-1 (time ran out)')).toBeInTheDocument();
        });
    });

    it('until the result is recorded on the server, the game on the screen goes on', async () => {
        renderBoard({
            '/profile/games/5/summary': () => ({game_id: 5, status: 'IN_PROGRESS', result: null, termination: null}),
        });
        await emitAct('match_found', MATCH);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(5000);
        });

        expect(screen.queryByText(/Game over/)).not.toBeInTheDocument();
        expect(screen.getByText('Rated game in progress')).toBeInTheDocument();
    });
});

describe('hall polling (task 41.24)', () => {
    // Production 06.12.2026: tabs left open for hours made ~300 requests per visitor - three every 1.5 s each.
    const calls = (path: string) => (fetch as unknown as Mock).mock.calls.filter(([url]) => String(url).includes(path)).length;
    const wait = (ms: number) => act(async () => {
        await vi.advanceTimersByTimeAsync(ms);
    });

    it('with no game and no search the hall asks once per IDLE_POLL_EVERY_MS, not every 1.5 s', async () => {
        renderBoard();
        await wait(3500);   // two ticks of 1.5 s pass
        expect(calls('/profile/games/my-active')).toBe(1);   // only the first poll, at once
        expect(calls('/profile/matchmaking/queue')).toBe(1);
    });

    it('while the player searches, one\'s own game is asked every tick: a lost match_found is caught fast (39.52)', async () => {
        renderBoard({'/profile/matchmaking/queue': () => [{user_id: 1, ticket: 't1', username: 'TestPlayer', rating: 1500,
            base_time_ms: 300000, increment_ms: 0, rated: true, category: 'blitz'}]});
        expect(await screen.findByTestId('own-challenge')).toBeInTheDocument();   // the search the server holds
        const before = calls('/profile/games/my-active');
        await wait(3100);   // two ticks of 1.5 s
        expect(calls('/profile/games/my-active') - before).toBeGreaterThanOrEqual(2);
    });

    it('a hidden tab asks nothing; shown again, it asks at once', async () => {
        let state: DocumentVisibilityState = 'hidden';
        Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => state});
        try {
            renderBoard();
            await wait(2000);
            expect(calls('/profile/games/my-active')).toBe(0);
            state = 'visible';
            await act(async () => {
                document.dispatchEvent(new Event('visibilitychange'));
            });
            await waitFor(() => expect(calls('/profile/games/my-active')).toBe(1));
        } finally {
            delete (document as unknown as {visibilityState?: unknown}).visibilityState;   // back to the jsdom getter
        }
    });
});

describe('opponent search', () => {
    it('a reloaded page shows the search the server still holds, and a cancel is not undone by a stale poll', async () => {
        // Owner's report of 06.12.2026 (41.26): the browser froze the tab and reloaded it; the challenge stayed in the
        // lobby, but the page forgot it was searching and showed "Lobby challenges 0".
        let listed = true;
        renderBoard({'/profile/matchmaking/queue': () => (listed ? [{user_id: 1, ticket: 't1', username: 'TestPlayer', rating: 1500,
            base_time_ms: 300000, increment_ms: 0, rated: true, category: 'blitz'}] : [])});
        expect(await screen.findByTestId('own-challenge')).toBeInTheDocument();
        expect(await screen.findByTestId('lobby-own-challenge')).toBeInTheDocument();
        expect(sendMock.mock.calls.filter(([action]) => action === 'join_queue')).toHaveLength(0);  // already published

        await act(async () => {
            fireEvent.click(screen.getByTestId('own-challenge-cancel'));
        });
        expect(sendMock.mock.calls.filter(([action]) => action === 'leave_queue')).toHaveLength(1);
        expect(screen.queryByTestId('own-challenge')).toBeNull();
        // A lobby poll that still lists the withdrawn challenge (sent before the cancel landed) does not bring it back:
        // showing the tab again makes the hall ask at once.
        const queueCalls = () => (fetch as unknown as Mock).mock.calls.filter(([url]) => String(url).includes('/matchmaking/queue')).length;
        const before = queueCalls();
        await act(async () => {
            document.dispatchEvent(new Event('visibilitychange'));
        });
        await waitFor(() => expect(queueCalls()).toBeGreaterThan(before));
        expect(screen.queryByTestId('own-challenge')).toBeNull();
        listed = false;
    });

    it('the search waits in the hall: the window closes, the own challenge shows above and in the lobby', async () => {
        // Owner's remark of 06.12.2026: while searching, the player must see the lobby and their own published challenge.
        // The server lists the challenge once it is published.
        const joined = () => sendMock.mock.calls.some(([action]) => action === 'join_queue');
        renderBoard({'/profile/matchmaking/queue': () => (joined() ? [{user_id: 1, ticket: 't1', username: 'TestPlayer', rating: 1500,
            base_time_ms: 300000, increment_ms: 3000, rated: true, category: 'blitz'}] : [])});
        await openHuman();
        await act(async () => {
            fireEvent.click(await screen.findByRole('button', {name: /Find an opponent/}));
        });
        expect(sendMock.mock.calls.filter(([action]) => action === 'join_queue')).toHaveLength(1);
        expect(screen.queryByTestId('new-game')).toBeNull();
        expect(await screen.findByTestId('own-challenge')).toBeInTheDocument();
        const own = await screen.findByTestId('lobby-own-challenge');
        expect(own).toHaveTextContent('Your challenge — everyone in the lobby sees it');
        expect(own).toHaveTextContent('TestPlayer (you)');
        expect(own.querySelector('button')).toBeNull();   // nobody accepts their own challenge
    });

    it('after the WebSocket reconnects the challenge returns to the lobby', async () => {
        renderBoard();
        await openHuman();
        await act(async () => {
            fireEvent.click(await screen.findByRole('button', {name: /Find an opponent/}));
        });
        const joinsBefore = sendMock.mock.calls.filter(([action]) => action === 'join_queue').length;
        expect(joinsBefore).toBe(1);

        await emitAct('connected', {event: 'connected'});

        const joins = sendMock.mock.calls.filter(([action]) => action === 'join_queue');
        expect(joins).toHaveLength(2);
        expect(joins[1][1]).toEqual(joins[0][1]);
    });

    it('connected without an active search sends nothing', async () => {
        renderBoard();
        await emitAct('connected', {event: 'connected'});
        expect(sendMock.mock.calls.filter(([action]) => action === 'join_queue')).toHaveLength(0);
    });

    it('"you are already playing" when the game has already started is not shown as an error', async () => {
        renderBoard({'/profile/games/my-active': () => ({...MATCH, active: true})});
        await emitAct('match_found', MATCH);
        await emitAct('error', {event: 'error', code: 'self_in_game', message: 'You are already playing a game'});

        expect(screen.queryByText('You are already playing a game')).not.toBeInTheDocument();
    });

    it('a server refusal with a code is shown from the catalogue in the player\'s language and is translated when the language changes', async () => {
        renderBoard();
        await emitAct('error', {
            event: 'error', code: 'rating_out_of_range',
            params: {rating: 1500, min: 1600, max: 1800}, message: 'Your rating 1500 is outside the challenge range (1600–1800)',
        });
        expect(screen.getByText('Your rating 1500 is outside the challenge range (1600–1800)')).toBeInTheDocument();

        act(() => setLanguage('uk', {persist: false}));
        expect(screen.getByText('Ваш рейтинг 1500 поза діапазоном виклику (1600–1800)')).toBeInTheDocument();
    });
});

describe('game chat height (task 44.3)', () => {
    it('the Chat tab of a live game lets the chat fill the side column; a spectator reading it under the moves keeps it compact', async () => {
        renderBoard();
        await emitAct('match_found', MATCH);
        fireEvent.click(screen.getByTestId('side-tab-chat'));
        expect(screen.getByTestId('game-chat-panel').className).toContain('xl:flex-1');
        expect(screen.getByPlaceholderText('Write a message…')).toBeInTheDocument();
    });

    it('no blank strip above the moves or the chat while no premove is set (owner requests 09.12 and 19.12)', async () => {
        renderBoard();
        await emitAct('match_found', MATCH);
        expect(screen.queryByTestId('premove-bar')).toBeNull();                 // Moves: the list takes the place
        fireEvent.click(screen.getByTestId('side-tab-chat'));
        expect(screen.queryByTestId('premove-bar')).toBeNull();
        // The wide chat reads at 16 px (owner request 09.12); the feed and the input both.
        expect(screen.getByTestId('game-chat-feed').className).toContain('xl:text-base');
        expect(screen.getByPlaceholderText('Write a message…').className).toContain('xl:text-base');
    });
});

describe('spectator', () => {
    const SPECTATE = {
        event: 'spectate_started', game_id: 9,
        white_username: 'Alpha', white_rating: 1600, black_username: 'Beta', black_rating: 1610,
        base_time_ms: 180000, increment_ms: 0, white_time_ms: 170000, black_time_ms: 175000,
        fen: '', pgn: '1. e4 e5', state_version: 2,
    };

    it('cannot write in the chat, move pieces and does not see the sandbox buttons', async () => {
        renderBoard({}, {spectate: SPECTATE.game_id});
        await emitAct('spectate_started', SPECTATE);

        expect(screen.getByText('Spectators can only read the chat.')).toBeInTheDocument();
        expect(screen.queryByPlaceholderText('Write a message…')).not.toBeInTheDocument();
        expect(screen.getByTestId('game-chat-panel').className).not.toContain('xl:flex-1');   // under the move list
        expect(screen.queryByRole('button', {name: /Reset board/})).not.toBeInTheDocument();

        const whitePawn = document.querySelector('[data-square="d2"] > div.relative') as HTMLElement;
        fireEvent.pointerDown(whitePawn, {button: 0, pointerType: 'mouse', clientX: 10, clientY: 10});
        fireEvent.pointerUp(window, {clientX: 10, clientY: 10});
        expect(screen.queryByText(/Premove:/)).not.toBeInTheDocument();
    });

    it('the start of one\'s own game ends spectating on the server', async () => {
        renderBoard({}, {spectate: SPECTATE.game_id});
        await emitAct('spectate_started', SPECTATE);
        await emitAct('match_found', MATCH);

        expect(sendMock).toHaveBeenCalledWith('leave_spectate', {game_id: 9});
        // The moves of the watched game no longer reach the board.
        await emitAct('move_made', {game_id: 9, state_version: 3, pgn: '1. e4 e5 2. Nf3', san: 'Nf3', game_over: false});
        expect(screen.queryByText('Nf3')).not.toBeInTheDocument();
    });
});

describe('result of a game with a person', () => {
    it('after the game ends — the review of this game and the key moves; during the game the review is not requested', async () => {
        renderBoard({
            '/profile/games/my-active': () => ({...MATCH, active: true}),
            '/analysis/game/5': () => analysisReport({
                white: {accuracy: 91}, black: {accuracy: 64},
                moves: [{ply: 1, move_number: 1, color: 'white', san: 'e4'}, {ply: 2, move_number: 1, color: 'black', san: 'f6'}],
                summary: {kind: 'decisive_blunder', turning_point_ply: 2, lead_changes: 0, equal_share: 0.5,
                          white: {best_ply: 1, worst_ply: null}, black: {best_ply: null, worst_ply: 2}},
            }),
            '/learn/after-game/5': () => ({cards: []}),
        });
        await emitAct('match_found', MATCH);
        const analysisCalls = () => (vi.mocked(fetch).mock.calls as unknown as [string][]).filter(([url]) => String(url).includes('/analysis/game/'));
        expect(analysisCalls()).toHaveLength(0);  // fair play: during the game — not a single review request

        await emitAct('game_over', {game_id: 5, result: '1-0', reason: 'resignation'});
        const summary = await screen.findByTestId('game-summary');
        await waitFor(() => expect(summary.textContent).toContain('Decided by one mistake'));
        expect(String(analysisCalls()[0][0])).toContain('/analysis/game/5');
        expect(screen.queryByTestId('summary-recommendation')).toBeNull();  // we do not recommend a bot opponent
    });
});

describe('rematch', () => {
    it('leaving a finished game withdraws one\'s own rematch offer', async () => {
        renderBoard({'/profile/games/my-active': () => ({...MATCH, active: true})});
        await emitAct('match_found', MATCH);
        await emitAct('game_over', {game_id: 5, result: '1-0', reason: 'resignation'});

        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: /^Rematch$/}));
        });
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: /To the lobby/}));
        });

        expect(sendMock).toHaveBeenCalledWith('decline_rematch', {game_id: 5});
    });
});

describe('casual games', () => {
    it('the chosen type goes to the server over the open WebSocket only and returns after a reconnect', async () => {
        renderBoard();
        await openHuman();
        await act(async () => {
            fireEvent.click(await screen.findByRole('radio', {name: 'Casual'}));
        });
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: /Find an opponent/}));
        });

        const joins = () => sendMock.mock.calls.filter(([action]) => action === 'join_queue');
        expect(joins()[0][1]).toMatchObject({rated: false});
        const fetchMock = fetch as unknown as Mock;
        // One channel (review 2, C-15): with the socket open no HTTP join races the WebSocket one.
        expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/matchmaking/join'))).toBe(false);
        expect(screen.getByText(/casual challenge/)).toBeInTheDocument();
        // The search waits in the hall (the window closed, owner's remark of 06.12.2026). Reopened during the search,
        // the window does not let the type change - the challenge is already published.
        expect(screen.queryByTestId('new-game')).toBeNull();
        await act(async () => {
            fireEvent.click(screen.getByTestId('new-game-open'));
        });
        expect(await screen.findByRole('radio', {name: 'Rated'})).toBeDisabled();

        await emitAct('connected', {event: 'connected'});
        expect(joins()[1][1]).toMatchObject({rated: false});
    });

    it('an invitation by link is created of the chosen type', async () => {
        renderBoard();
        await openHuman();
        await act(async () => {
            fireEvent.click(await screen.findByRole('radio', {name: 'Casual'}));
            fireEvent.click(screen.getByRole('button', {name: /With a friend/}));
        });
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: /Generate and copy the link/}));
        });

        expect(sendMock).toHaveBeenCalledWith('create_invite', expect.objectContaining({rated: false}));
    });

    it('an invitation with odds (21.1): the kind of odds and who gives go to the server', async () => {
        renderBoard();
        await openHuman();
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: /With a friend/}));
        });
        fireEvent.change(screen.getByTestId('invite-odds-kind'), {target: {value: 'knight'}});
        expect(screen.getByTestId('invite-odds')).toHaveTextContent('does not change ratings');
        fireEvent.change(screen.getByTestId('invite-odds-giver'), {target: {value: 'opponent'}});
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: /Generate and copy the link/}));
        });
        expect(sendMock).toHaveBeenCalledWith('create_invite', expect.objectContaining({odds_kind: 'knight', odds_giver: 'acceptor'}));
    });

    it('"hourglass" (21.1): without choosing "who gives", the kind goes to the server; the waiting player\'s clock grows', async () => {
        renderBoard();
        await openHuman();
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: /With a friend/}));
        });
        fireEvent.change(screen.getByTestId('invite-odds-kind'), {target: {value: 'hourglass'}});
        expect(screen.queryByTestId('invite-odds-giver')).toBeNull();
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: /Generate and copy the link/}));
        });
        expect(sendMock).toHaveBeenCalledWith('create_invite', expect.objectContaining({odds_kind: 'hourglass'}));

        await emitAct('match_found', {...MATCH, hourglass: true});
        await act(async () => {
            await vi.advanceTimersByTimeAsync(5000);
        });
        // White thinks for 5 seconds (and the timers also follow real time - shouldAdvanceTime - so a loaded machine adds a
        // little): White has lost at least 5 s, and the hourglass keeps the sum of both clocks at 6:00 whatever the delay.
        const seconds = (text: string) => Number(text.slice(0, 2)) * 60 + Number(text.slice(3));
        const clocks = [...new Set(screen.getAllByText(/^0[23]:\d\d$/).map((el) => el.textContent ?? ''))].map(seconds);
        const [white, black] = [Math.min(...clocks), Math.max(...clocks)];
        expect(white).toBeLessThanOrEqual(175);
        expect(Math.abs(white + black - 360)).toBeLessThanOrEqual(1);  // each display rounds to whole seconds
    });

    it('a Fischer game (21.3): the variant goes to the server, the odds are hidden; the game is played on this board (48.35)', async () => {
        vi.stubGlobal('fetch', mockFetchRouter({
            '/profile/me': () => ({id: 1, username: 'TestPlayer', blitz_rating: 1500}),
            '/profile/matchmaking/queue': () => [], '/profile/games/live': () => [],
            '/profile/games/my-active': () => ({active: false}),
        }));
        render(
            <MemoryRouter initialEntries={['/']}>
                <Routes>
                    <Route path="/" element={<Chessboard/>}/>
                    {/* The old address of a live 960 game: the board must not send the player there any more (task 48.35). */}
                    <Route path="/play/960/live" element={<div data-testid="live-960-route"/>}/>
                </Routes>
            </MemoryRouter>,
        );
        await openHuman();
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: /With a friend/}));
        });
        fireEvent.change(screen.getByTestId('invite-variant-select'), {target: {value: 'chess960'}});
        expect(screen.queryByTestId('invite-odds')).toBeNull();
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: /Generate and copy the link/}));
        });
        expect(sendMock).toHaveBeenCalledWith('create_invite', expect.objectContaining({variant: 'chess960'}));
        expect(sendMock).not.toHaveBeenCalledWith('create_invite', expect.objectContaining({odds_kind: expect.anything()}));
        // A setup where White may castle with the h-file rook at once: king b1, rooks a1 and h1, nothing between b1 and h1.
        const start = 'rk5r/pppppppp/8/8/8/8/PPPPPPPP/RK5R w HAha - 0 1';
        await emitAct('match_found', {...MATCH, variant: 'chess960', fen: start,
            pgn: `[Variant "Chess960"]\n[SetUp "1"]\n[FEN "${start}"]`});
        expect(screen.queryByTestId('live-960-route')).toBeNull();
        const pieceOn = (square: string) => boardCell(square).querySelector('img')?.getAttribute('alt') ?? null;
        expect(pieceOn('b1')).toBe('white king');
        // The king shows castling on its own rook and on its target square; a click on the rook castles (the server's
        // notation: king takes rook), it does not pick the rook up.
        await act(async () => { fireEvent.click(boardCell('b1')); });
        expect(boardCell('h1').querySelector('[data-move-target]')).not.toBeNull();
        expect(boardCell('g1').querySelector('[data-move-target]')).not.toBeNull();
        await act(async () => { fireEvent.click(boardCell('h1')); });
        const sent = sendMock.mock.calls.filter(([action]: [string]) => action === 'make_move').at(-1)![1];
        expect(sent.move).toBe('b1h1');
        expect([pieceOn('g1'), pieceOn('f1'), pieceOn('b1'), pieceOn('h1')]).toEqual(['white king', 'white rook', null, null]);
        // The server's echo with its PGN keeps the castled position and the move list.
        await emitAct('move_made', {game_id: 5, state_version: 1, san: 'O-O', uci: 'b1h1',
            fen: 'rk5r/pppppppp/8/8/8/8/PPPPPPPP/R4RK1 b ha - 1 1',
            pgn: `[Variant "Chess960"]\n[SetUp "1"]\n[FEN "${start}"]\n\n1. O-O`});
        expect([pieceOn('g1'), pieceOn('f1')]).toEqual(['white king', 'white rook']);
        expect(screen.getAllByText('O-O').length).toBeGreaterThan(0);
    });

    it('the type of a game in progress is taken from the server snapshot, the rating change is not shown', async () => {
        const casual = {...MATCH, is_rated: false};
        renderBoard({'/profile/games/my-active': () => ({...casual, active: true})});
        await emitAct('match_found', casual);

        expect(screen.getByText('Casual game in progress')).toBeInTheDocument();

        await emitAct('game_over', {game_id: 5, result: '1-0', reason: 'resignation', white_delta: 0, black_delta: 0});
        expect(screen.queryByText('(+0)')).not.toBeInTheDocument();
    });

    it('a rated game shows the rating change', async () => {
        renderBoard({'/profile/games/my-active': () => ({...MATCH, active: true})});
        await emitAct('match_found', MATCH);
        expect(screen.getByText('Rated game in progress')).toBeInTheDocument();

        await emitAct('game_over', {game_id: 5, result: '1-0', reason: 'resignation', white_delta: 8, black_delta: -8});
        expect(screen.getByText('(+8)')).toBeInTheDocument();
    });

    it('a casual challenge is marked in the lobby', async () => {
        renderBoard({
            '/profile/matchmaking/queue': () => [
                {user_id: 7, ticket: 't7', username: 'Friendly', rating: 1500, base_time_ms: 180000, increment_ms: 0, rated: false},
                {user_id: 8, ticket: 't8', username: 'Serious', rating: 1500, base_time_ms: 180000, increment_ms: 0, rated: true},
            ],
        });
        // The lobby is always in the left column of the game hall (the "Bots / Lobby" tabs are gone: bots are in the "New game" window).
        const friendly = (await screen.findByText('Friendly')).closest('div')!.parentElement!;
        expect(friendly.textContent).toContain('casual');
        const serious = screen.getByText('Serious').closest('div')!.parentElement!;
        expect(serious.textContent).not.toContain('casual');
    });
});

describe('spectator mode from the "View" page (16.3)', () => {
    it('the board itself asks the server to show the game from location.state', async () => {
        vi.stubGlobal('fetch', mockFetchRouter({
            '/profile/me': () => ({id: 1, username: 'TestPlayer', blitz_rating: 1500}),
            '/profile/matchmaking/queue': () => [],
            '/profile/games/live': () => [],
            '/profile/games/my-active': () => ({active: false}),
        }));
        render(
            <MemoryRouter initialEntries={[{pathname: '/', state: {spectate: 42}}]}>
                <Chessboard/>
            </MemoryRouter>,
        );
        await act(async () => undefined);
        expect(sendMock).toHaveBeenCalledWith('spectate_game', {game_id: 42});
    });
});

describe('a direct challenge from the profile (17.1, 44.14)', () => {
    it('the window asks the terms first, then the board creates the invitation with them and sends it', async () => {
        const fetchMock = mockFetchRouter({
            '/profile/me': () => ({id: 1, username: 'TestPlayer', blitz_rating: 1500}),
            '/profile/matchmaking/queue': () => [],
            '/profile/games/live': () => [],
            '/profile/games/my-active': () => ({active: false}),
            '/social/challenge/magnus': () => ({sent: true, online: true}),
            '/profile/matchmaking/invite/abc12345/cancel': () => ({status: 'cancelled'}),
        });
        vi.stubGlobal('fetch', fetchMock);
        render(
            <MemoryRouter initialEntries={[{pathname: '/', state: {challenge: 'magnus'}}]}>
                <Chessboard/>
            </MemoryRouter>,
        );
        await act(async () => undefined);
        // Task 44.14: nothing goes out before the player chose the terms in the window.
        const dialog = await screen.findByTestId('challenge-dialog');
        expect(dialog).toHaveTextContent('Challenge magnus');
        expect(sendMock).not.toHaveBeenCalledWith('create_invite', expect.anything());
        fireEvent.click(within(dialog).getByTestId('time-control-rapid-10+0'));
        fireEvent.click(within(within(dialog).getByTestId('challenge-rated')).getByRole('radio', {name: 'Casual'}));
        fireEvent.click(within(within(dialog).getByTestId('challenge-color')).getByRole('radio', {name: /Black/}));
        await act(async () => { fireEvent.click(within(dialog).getByTestId('challenge-send')); });
        expect(screen.queryByTestId('challenge-dialog')).toBeNull();
        expect(sendMock).toHaveBeenCalledWith('create_invite', expect.objectContaining({
            base_time_ms: 600_000, increment_ms: 0, color_pref: 'black', rated: false,
        }));
        await emitAct('invite_created', {code: 'abc12345'});
        // "Your challenge": who challenges whom and on the terms chosen in the window.
        const card = await screen.findByTestId('own-challenge');
        expect(card).toHaveTextContent('TestPlayer');
        expect(card).toHaveTextContent('magnus');
        expect(screen.getByTestId('own-challenge-terms')).toHaveTextContent(/10 min.*Rapid.*Casual/);
        const calls = () => (fetchMock as unknown as { mock: { calls: [string, RequestInit][] } }).mock.calls;
        const call = calls().find(([url]) => String(url).includes('/social/challenge/magnus'))!;
        expect(JSON.parse(String(call[1].body))).toEqual({code: 'abc12345'});

        // The owner's report of 11.12.2026: a direct challenge can be cancelled - the invitation is withdrawn on the
        // server (nobody can accept the link any more) and the card goes away.
        await act(async () => { fireEvent.click(screen.getByTestId('own-challenge-cancel')); });
        const cancel = calls().find(([url]) => String(url).includes('/profile/matchmaking/invite/abc12345/cancel'));
        expect(cancel?.[1].method).toBe('POST');
        expect(screen.queryByTestId('own-challenge')).toBeNull();
    });

    it('"Cancel" in the window sends no invitation and no challenge', async () => {
        const fetchMock = mockFetchRouter({
            '/profile/me': () => ({id: 1, username: 'TestPlayer', blitz_rating: 1500}),
            '/profile/matchmaking/queue': () => [],
            '/profile/games/live': () => [],
            '/profile/games/my-active': () => ({active: false}),
        });
        vi.stubGlobal('fetch', fetchMock);
        render(
            <MemoryRouter initialEntries={[{pathname: '/', state: {challenge: 'magnus'}}]}>
                <Chessboard/>
            </MemoryRouter>,
        );
        const dialog = await screen.findByTestId('challenge-dialog');
        await act(async () => { fireEvent.click(within(dialog).getByRole('button', {name: 'Cancel'})); });
        expect(screen.queryByTestId('challenge-dialog')).toBeNull();
        expect(sendMock).not.toHaveBeenCalledWith('create_invite', expect.anything());
        const calls = (fetchMock as unknown as { mock: { calls: [string, RequestInit][] } }).mock.calls;
        expect(calls.some(([url]) => String(url).includes('/social/challenge/'))).toBe(false);
    });
});

describe('"your game has started" in a hidden tab (task 44.15)', () => {
    afterEach(() => {
        Reflect.deleteProperty(document, 'hidden');
        document.dispatchEvent(new Event('visibilitychange'));   // the tab is shown: the title stops blinking
    });

    it('a game that starts while the tab is hidden plays the louder signal and blinks the title, not the quiet chime', async () => {
        Object.defineProperty(document, 'hidden', {configurable: true, get: () => true});
        renderBoard({'/profile/games/my-active': () => ({...MATCH, active: true})});
        const play = soundEngine.play as unknown as Mock;
        play.mockClear();
        await emitAct('match_found', MATCH);
        expect(play).toHaveBeenCalledWith('your_game');
        expect(play).not.toHaveBeenCalledWith('start');
        expect(document.title).toBe('Your game has started');
    });

    it('a visible tab keeps the ordinary start sound', async () => {
        renderBoard({'/profile/games/my-active': () => ({...MATCH, active: true})});
        const play = soundEngine.play as unknown as Mock;
        play.mockClear();
        await emitAct('match_found', MATCH);
        expect(play).toHaveBeenCalledWith('start');
        expect(play).not.toHaveBeenCalledWith('your_game');
    });
});

describe('back to the tournament after an arena game (owner request 13.12.2026)', () => {
    it('a finished arena game shows a big link to the arena page, asking it to show the player\'s place', async () => {
        renderBoard({'/profile/games/my-active': () => ({...MATCH, active: true})});
        await emitAct('match_found', {...MATCH, arena_id: 12, berserk_allowed: true});
        expect(screen.queryByTestId('back-to-arena')).toBeNull();               // not while the game runs

        await emitAct('game_over', {game_id: 5, result: '1-0', reason: 'resignation'});

        const link = screen.getByTestId('back-to-arena');
        expect(link).toHaveAttribute('href', '/arenas/12');
        expect(link).toHaveTextContent('Back to the tournament');
    });

    // Owner request 19.12.2026 (after the reference sites): during and after an arena game the column beside the board
    // shows the tournament - its place, the score against this opponent, the standings - and the bars the places.
    it('an arena game shows its tournament instead of the lobby, and the places beside the names', async () => {
        const now = Date.now();
        const arena12 = {
            id: 12, status: 'running', format: 'arena', base_time_ms: 180_000, increment_ms: 2000,
            starts_at: new Date(now - 600_000).toISOString(), ends_at: new Date(now + 1_800_000).toISOString(),
            standings: [
                {place: 1, username: 'Leader', score: 8, games: 4, wins: 4, fire: true, rating: 1900},
                {place: 2, username: 'Rival', score: 4, games: 3, wins: 2, fire: false, rating: 1510},
                {place: 3, username: 'TestPlayer', score: 2, games: 2, wins: 1, fire: false, rating: 1500},
            ],
            me: {username: 'TestPlayer', joined: true, waiting: false, current_game_id: 5,
                versus: {username: 'Rival', mine: 1, theirs: 0.5}},
        };
        renderBoard({'/profile/games/my-active': () => ({...MATCH, active: true}), '/arenas/12': () => arena12});
        await emitAct('match_found', {...MATCH, arena_id: 12});

        const panel = await screen.findByTestId('arena-game-panel');
        expect(screen.queryByTestId('lobby-tab-lobby')).toBeNull();
        expect(screen.getByTestId('arena-game-panel-link')).toHaveAttribute('href', '/arenas/12');
        expect(screen.getByTestId('arena-game-panel-place')).toHaveTextContent('Your place: 3 of 3, 2 pts');
        expect(screen.getByTestId('arena-game-panel-versus')).toHaveTextContent('Against Rival in this tournament: 1 : ½');
        expect(screen.getByTestId('arena-game-panel-my-row')).toHaveTextContent('TestPlayer');
        expect(screen.getByTestId('arena-game-panel-opponent-row')).toHaveTextContent('Rival');
        expect(panel).toHaveTextContent('Leader');
        expect(screen.getAllByTestId('player-bar-place').map((el) => el.textContent).sort()).toEqual(['#2', '#3']);

        // After the game: the way back, and "Pause" - the same table without looking for the next opponent.
        await emitAct('game_over', {game_id: 5, result: '1-0', reason: 'resignation'});
        expect(screen.getByTestId('arena-game-panel')).toBeInTheDocument();
        expect(screen.getByTestId('arena-pause')).toHaveAttribute('href', '/arenas/12');
    });

    it('"Pause" goes back to the table without a search for the next opponent', async () => {
        vi.stubGlobal('fetch', mockFetchRouter({
            '/profile/me': () => ({id: 1, username: 'TestPlayer', blitz_rating: 1500}),
            '/profile/matchmaking/queue': () => [], '/profile/games/live': () => [],
            '/profile/games/my-active': () => ({...MATCH, active: true}),
        }));
        const ArenaRoute = () => <div data-testid="arena-route">{JSON.stringify(useLocation().state)}</div>;
        render(
            <MemoryRouter initialEntries={['/']}>
                <Routes>
                    <Route path="/" element={<Chessboard/>}/>
                    <Route path="/arenas/:arenaId" element={<ArenaRoute/>}/>
                </Routes>
            </MemoryRouter>,
        );
        await emitAct('match_found', {...MATCH, arena_id: 12});
        await emitAct('game_over', {game_id: 5, result: '1-0', reason: 'resignation'});
        await act(async () => { fireEvent.click(screen.getByTestId('arena-pause')); });
        expect(JSON.parse(screen.getByTestId('arena-route').textContent ?? '')).toEqual({fromGame: true});
    });

    it('a game outside an arena has no such link', async () => {
        renderBoard({'/profile/games/my-active': () => ({...MATCH, active: true})});
        await emitAct('match_found', MATCH);
        await emitAct('game_over', {game_id: 5, result: '1-0', reason: 'resignation'});
        expect(screen.queryByTestId('back-to-arena')).toBeNull();
    });

    // Task 48.23 (owner, 15.12.2026): after an arena game the player goes back to the tournament, not anywhere else.
    it('has no rematch and no way to the lobby; an opponent\'s rematch offer is not shown either', async () => {
        renderBoard({'/profile/games/my-active': () => ({...MATCH, active: true})});
        await emitAct('match_found', {...MATCH, arena_id: 12});
        await emitAct('game_over', {game_id: 5, result: '1-0', reason: 'resignation'});
        await emitAct('rematch_offered', {game_id: 5, player_id: 2});
        expect(screen.queryByRole('button', {name: 'Rematch'})).toBeNull();
        expect(screen.queryByRole('button', {name: 'To the lobby'})).toBeNull();
        expect(screen.queryByRole('button', {name: 'Accept rematch'})).toBeNull();
        expect(screen.getByRole('button', {name: 'Game review'})).toBeInTheDocument();
    });

    it('takes the player back to the arena by itself after a countdown, asking it to look for the next opponent', async () => {
        vi.stubGlobal('fetch', mockFetchRouter({
            '/profile/me': () => ({id: 1, username: 'TestPlayer', blitz_rating: 1500}),
            '/profile/matchmaking/queue': () => [], '/profile/games/live': () => [],
            '/profile/games/my-active': () => ({...MATCH, active: true}),
        }));
        const ArenaRoute = () => <div data-testid="arena-route">{JSON.stringify(useLocation().state)}</div>;
        render(
            <MemoryRouter initialEntries={['/']}>
                <Routes>
                    <Route path="/" element={<Chessboard/>}/>
                    <Route path="/arenas/:arenaId" element={<ArenaRoute/>}/>
                </Routes>
            </MemoryRouter>,
        );
        await emitAct('match_found', {...MATCH, arena_id: 12});
        await emitAct('game_over', {game_id: 5, result: '1-0', reason: 'resignation'});
        expect(screen.getByTestId('back-to-arena')).toHaveTextContent('Back to the tournament in 5 s');

        await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
        expect(screen.getByTestId('back-to-arena')).toHaveTextContent('in 3 s');
        expect(screen.queryByTestId('arena-route')).toBeNull();

        await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
        expect(JSON.parse(screen.getByTestId('arena-route').textContent ?? '')).toEqual({fromGame: true, autoSearch: true});
    });

    it('a new arena game during the countdown stops it, and its own end counts from five again', async () => {
        renderBoard({'/profile/games/my-active': () => ({...MATCH, active: true})});
        await emitAct('match_found', {...MATCH, arena_id: 12});
        await emitAct('game_over', {game_id: 5, result: '1-0', reason: 'resignation'});
        await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
        expect(screen.getByTestId('back-to-arena')).toHaveTextContent('in 2 s');

        await emitAct('match_found', {...MATCH, game_id: 6, arena_id: 12});
        expect(screen.queryByTestId('back-to-arena')).toBeNull();
        await emitAct('game_over', {game_id: 6, result: '0-1', reason: 'resignation'});
        expect(screen.getByTestId('back-to-arena')).toHaveTextContent('in 5 s');
    });

    it('the next, non-arena game forgets the arena', async () => {
        renderBoard({'/profile/games/my-active': () => ({...MATCH, active: true})});
        await emitAct('match_found', {...MATCH, arena_id: 12});
        await emitAct('game_over', {game_id: 5, result: '1-0', reason: 'resignation'});
        await emitAct('match_found', {...MATCH, game_id: 6});
        await emitAct('game_over', {game_id: 6, result: '0-1', reason: 'resignation'});
        expect(screen.queryByTestId('back-to-arena')).toBeNull();
    });
});
