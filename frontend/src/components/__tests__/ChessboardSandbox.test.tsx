// --- FILE: frontend/src/components/__tests__/ChessboardSandbox.test.tsx ---
// The free board (no game) in Chessboard.tsx: paging through moves with keys and buttons, pawn promotion (choice,
// cancel, Esc), dragging a piece (a move, a drop beside the board, by the frame coordinates), stretching the board by the corner
// and resetting by double click, saving the appearance in localStorage, parsing a position from the navigation state.
// The network is stubbed as in the neighbouring Chessboard*.test.tsx tests; a move is made by clicks through test/boardMoves.ts.

import {act, cleanup, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import Chessboard from '../Chessboard';
import {mockFetchRouter} from '../../test/mocks';
import {setToken} from '../../services/authToken';
import {boardCell, playMove} from '../../test/boardMoves';
import {soundEngine} from '../../services/soundEngine';
import {makeI18n} from '../../i18n';
import {setDevicePixelRatio} from '../../test/devicePixelRatio';

vi.mock('../../services/gameSocket', () => ({
    gameSocket: {connect: vi.fn(), setBoard: vi.fn(), setLiveGame: vi.fn(), disconnect: vi.fn(), send: vi.fn(), on: vi.fn(), off: vi.fn()},
}));

vi.mock('../../services/soundEngine', async (importOriginal) => {
    const actual = await importOriginal<typeof import('../../services/soundEngine')>();
    return {
        ...actual,
        soundEngine: {play: vi.fn(), isMuted: vi.fn(() => false), toggleMute: vi.fn(() => false)},
    };
});

const PROMO_FEN = '8/P6k/8/8/8/8/8/K7 w - - 0 1';

async function renderBoard(initialEntries: Array<string | { pathname: string; state: unknown }> = ['/']) {
    vi.stubGlobal('fetch', mockFetchRouter({
        '/profile/me': () => ({id: 1, username: 'TestPlayer', blitz_rating: 1500}),
        '/profile/matchmaking/queue': () => [],
        '/profile/games/live': () => [],
        '/profile/games/my-active': () => ({active: false}),
    }));
    render(
        <MemoryRouter initialEntries={initialEntries}>
            <Chessboard/>
        </MemoryRouter>,
    );
    await screen.findByTestId('new-game-open');
}

const pieceAt = (square: string) => boardCell(square).querySelector('img')?.getAttribute('alt') ?? null;

async function key(k: string) {
    await act(async () => {
        fireEvent.keyDown(window, {key: k});
    });
}

/** Opens the position tools ("..." under the move list), where the FEN field lives. */
async function fenField() {
    if (!screen.queryByTestId('board-tools')) fireEvent.click(await screen.findByTestId('board-tools-toggle'));
    return screen.findByLabelText('Position in FEN');
}

async function loadFen(fen: string) {
    fireEvent.change(await fenField(), {target: {value: fen}});
    await act(async () => {
        fireEvent.click(screen.getByRole('button', {name: /Set up/}));
    });
}

beforeEach(() => {
    setToken('test-token');
    vi.mocked(soundEngine.play).mockClear();
});

afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    localStorage.clear();
});

describe('paging through moves on the free board', () => {
    it('arrows and buttons rewind the position; the sound plays on every step', async () => {
        await renderBoard();
        await playMove('e2', 'e4');
        await playMove('e7', 'e5');
        expect(pieceAt('e5')).toBe('black pawn');

        await key('ArrowLeft');
        expect(pieceAt('e5')).toBeNull();
        expect(pieceAt('e4')).toBe('white pawn');
        await key('ArrowLeft');
        expect(pieceAt('e4')).toBeNull();
        await key('ArrowLeft');  // already at the start — nothing changes
        expect(pieceAt('e2')).toBe('white pawn');

        await key('ArrowRight');
        expect(pieceAt('e4')).toBe('white pawn');
        await key('ArrowRight');
        expect(pieceAt('e5')).toBe('black pawn');
        await key('ArrowRight');  // already the live position
        expect(pieceAt('e5')).toBe('black pawn');

        await key('ArrowUp');
        expect(pieceAt('e4')).toBeNull();
        await key('ArrowUp');  // a repeat — no changes
        await key('ArrowDown');
        expect(pieceAt('e5')).toBe('black pawn');
        await key('ArrowDown');

        fireEvent.click(screen.getByTitle(/To the start of the game/));
        expect(pieceAt('e4')).toBeNull();
        fireEvent.click(screen.getByTitle(/Move forward/));
        expect(pieceAt('e4')).toBe('white pawn');
        fireEvent.click(screen.getByTitle(/Move forward/));
        expect(pieceAt('e5')).toBe('black pawn');
        fireEvent.click(screen.getByTitle(/Move back/));
        expect(pieceAt('e5')).toBeNull();
        fireEvent.click(screen.getByTitle(/To the last move/));
        expect(pieceAt('e5')).toBe('black pawn');
        expect(vi.mocked(soundEngine.play)).toHaveBeenCalled();
    });

    it('keys in an input field do not page through the game, Esc clears the piece selection', async () => {
        await renderBoard();
        await playMove('e2', 'e4');
        const input = await fenField();
        await act(async () => {
            fireEvent.keyDown(input, {key: 'ArrowLeft'});
        });
        expect(pieceAt('e4')).toBe('white pawn');

        await act(async () => {
            fireEvent.click(boardCell('e7'));
        });
        await key('Escape');
        await act(async () => {
            fireEvent.click(boardCell('e5'));
        });
        expect(pieceAt('e5')).toBeNull();  // there was no selection — a click on an empty square moves nothing
    });
});

describe('pawn promotion', () => {
    async function openPromotion() {
        await renderBoard();
        await loadFen(PROMO_FEN);
        await playMove('a7', 'a8');
    }

    it('choosing a piece in the window puts it on the promotion square', async () => {
        await openPromotion();
        expect(screen.getByText(/Pawn promotion \(a8\)/)).toBeInTheDocument();
        await act(async () => {
            fireEvent.click(screen.getByTitle('Rook'));
        });
        expect(pieceAt('a8')).toBe('white rook');
    });

    it('cancelling with the cross, Esc and a click on the background close the window without a move', async () => {
        await openPromotion();
        fireEvent.click(screen.getByRole('button', {name: /Cancel/}));
        expect(screen.queryByText(/Pawn promotion/)).toBeNull();
        expect(pieceAt('a7')).toBe('white pawn');

        await playMove('a7', 'a8');
        await key('Escape');
        expect(screen.queryByText(/Pawn promotion/)).toBeNull();

        await playMove('a7', 'a8');
        await act(async () => {
            fireEvent.click(boardCell('b3'));  // a click on a square with the window open closes it
        });
        expect(screen.queryByText(/Pawn promotion/)).toBeNull();
        expect(pieceAt('a7')).toBe('white pawn');
    });
});

describe('dragging a piece', () => {
    function grab(square: string) {
        const piece = boardCell(square).querySelector('div.relative') as HTMLElement;
        fireEvent.pointerDown(piece, {button: 0, pointerType: 'mouse', clientX: 50, clientY: 50});
    }

    it('a drop over a square makes a move; the piece ghost follows the pointer', async () => {
        await renderBoard();
        grab('e2');
        expect(screen.getByTestId('drag-ghost')).toBeInTheDocument();
        document.elementsFromPoint = vi.fn(() => [boardCell('e4')]);
        fireEvent.pointerMove(window, {clientX: 80, clientY: 90});
        expect(screen.getByTestId('drag-ghost').style.left).toBe('80px');
        // The square under the pointer is outlined: the player sees where the piece will land.
        expect(boardCell('e4').querySelector('[data-testid="drag-target"]')).not.toBeNull();
        expect(screen.getAllByTestId('drag-target')).toHaveLength(1);

        await act(async () => {
            fireEvent.pointerUp(window, {clientX: 80, clientY: 90});
        });
        expect(pieceAt('e4')).toBe('white pawn');
        expect(screen.queryByTestId('drag-ghost')).toBeNull();
    });

    it('if there is no square under the pointer, the cell is found by the board frame coordinates', async () => {
        await renderBoard();
        // The board's own group by its name: other groups (the lobby filter) may come first in the markup.
        const frame = screen.getByRole('group', {name: makeI18n('en').t('a11y.board')}).parentElement as HTMLElement;
        vi.spyOn(frame, 'getBoundingClientRect').mockReturnValue(
            {left: 0, top: 0, width: 800, height: 800, right: 800, bottom: 800, x: 0, y: 0, toJSON: () => ({})} as DOMRect,
        );
        grab('d2');
        document.elementsFromPoint = vi.fn(() => []);
        // No frame (BOARD_FRAME_PX = 0), the squares fill 800 px: column d — index 3 (x 300..400), row 4 — index 4
        // from the top (y 400..500).
        await act(async () => {
            fireEvent.pointerUp(window, {clientX: 350, clientY: 450});
        });
        expect(pieceAt('d4')).toBe('white pawn');
    });

    it('a drop beside the board makes no move and removes the ghost', async () => {
        await renderBoard();
        grab('e2');
        document.elementsFromPoint = vi.fn(() => []);
        await act(async () => {
            fireEvent.pointerUp(window, {clientX: -500, clientY: -500});
        });
        expect(pieceAt('e2')).toBe('white pawn');
        expect(screen.queryByTestId('drag-ghost')).toBeNull();
    });

    it('a piece of the other colour cannot be taken on the free board', async () => {
        await renderBoard();
        grab('e7');
        expect(screen.queryByTestId('drag-ghost')).toBeNull();
    });
});

describe('board size and appearance', () => {
    it('a narrow window: the player bars are above and below the board; a wide one: in the right column beside it', async () => {
        await renderBoard();
        let bars = screen.getAllByTestId('player-bar');
        expect(bars).toHaveLength(2);
        for (const bar of bars) expect(screen.getByTestId('board-column')).toContainElement(bar);
        cleanup();

        vi.stubGlobal('matchMedia', (query: string) => ({
            matches: query === '(min-width: 1280px)', media: query,
            addEventListener: () => undefined, removeEventListener: () => undefined,
        }));
        try {
            await renderBoard();
            bars = screen.getAllByTestId('player-bar');
            expect(bars).toHaveLength(2);
            const side = screen.getByTestId('side-column');
            for (const bar of bars) {
                expect(side).toContainElement(bar);
                expect(bar.style.width).toBe('');
            }
            // The top bar opens the column, the bottom bar closes it.
            expect(side.firstElementChild).toBe(bars[0]);
            expect(side.lastElementChild).toContainElement(bars[1]);
        } finally {
            vi.unstubAllGlobals();
        }
    });

    it('the free board is quiet: no clocks, no session score, the position tools open behind "..."', async () => {
        await renderBoard();
        expect(screen.queryByTestId('player-clock')).toBeNull();
        expect(screen.queryByTestId('session-score')).toBeNull();
        expect(screen.queryByLabelText('Position in FEN')).toBeNull();
        expect(screen.queryByTestId('describe-position')).toBeNull();
        const toggle = screen.getByTestId('board-tools-toggle');
        fireEvent.click(toggle);
        expect(toggle).toHaveAttribute('aria-expanded', 'true');
        expect(screen.getByLabelText('Position in FEN')).toBeInTheDocument();
        expect(screen.getByRole('button', {name: /Reset board/})).toBeDisabled();
        expect(screen.getByTestId('describe-position')).toBeInTheDocument();
        fireEvent.click(toggle);
        expect(screen.queryByTestId('board-tools')).toBeNull();
        // "Undo move" stays on screen.
        expect(screen.getByRole('button', {name: /Undo move/})).toBeInTheDocument();
    });

    it('the corner shrinks the board and remembers the size, a double click returns the largest (and forgets the size)', async () => {
        await renderBoard();
        const handle = screen.getByTitle(/Drag to resize/);
        fireEvent.pointerDown(handle, {clientX: 100, clientY: 100});
        expect(document.body.style.cursor).toBe('nwse-resize');
        fireEvent.pointerMove(window, {clientX: 60, clientY: 60});
        expect(Number(localStorage.getItem('regence_board_size_v2'))).toBeGreaterThan(0);
        fireEvent.pointerUp(window);
        expect(document.body.style.cursor).toBe('');

        fireEvent.doubleClick(handle);
        expect(localStorage.getItem('regence_board_size_v2')).toBeNull();
    });

    it('a position from the navigation state (a puzzle review) is put on the board', async () => {
        await renderBoard([{pathname: '/', state: {analyzeFen: PROMO_FEN}}]);
        expect(pieceAt('a7')).toBe('white pawn');
        expect(pieceAt('e2')).toBeNull();
    });

    it('the choice of set and theme is saved in the browser, a click outside closes the window', async () => {
        await renderBoard();
        fireEvent.click(screen.getByTitle('Choose the piece set, theme and size of the board'));
        const sizeSlider = document.querySelector('input[type="range"]') as HTMLInputElement;
        expect(sizeSlider).not.toBeNull();
        fireEvent.change(sizeSlider, {target: {value: '400'}});
        expect(localStorage.getItem('regence_board_size_v2')).toBe('400');
        fireEvent.click(screen.getByRole('button', {name: /Auto/}));
        expect(localStorage.getItem('regence_board_size_v2')).toBeNull();

        // The set and theme buttons are in grids of five columns of the appearance window; the locked (disabled) ones are not touched.
        const grids = Array.from(document.querySelectorAll('.grid-cols-5'));
        expect(grids.length).toBeGreaterThanOrEqual(2);
        for (const grid of grids) {
            const option = grid.querySelectorAll<HTMLButtonElement>('button:not([disabled])');
            fireEvent.click(option[option.length - 1]);
        }
        expect(localStorage.getItem('regence_piece_set')).not.toBeNull();
        expect(localStorage.getItem('regence_board_theme')).not.toBeNull();

        fireEvent.mouseDown(document.body);
        expect(document.querySelector('input[type="range"]')).toBeNull();
    });
    it("at the owner's 125 % the board is squares of whole device pixels, whatever room the page leaves it", async () => {
        // A side the page computes is a fraction of a device pixel a square at 125 %, painted a pixel apart (owner,
        // 25.12.2026); ui/boardGeometry.ts rounds the board down to whole squares.
        setDevicePixelRatio(1.25);
        try {
            await renderBoard();
            const box = (boardCell('a1').closest('.grid-cols-8') as HTMLElement).parentElement as HTMLElement;
            const square = (Number.parseFloat(box.style.width) * 1.25) / 8;
            expect(Math.abs(square - Math.round(square)) * 8).toBeLessThan(1 / 64);
            expect(box.style.height).toBe(box.style.width);
        } finally {
            setDevicePixelRatio(1);
        }
    });
});
