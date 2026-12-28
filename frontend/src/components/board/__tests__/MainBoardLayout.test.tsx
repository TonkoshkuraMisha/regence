// The main board shell (task 48.40): every board screen shows the game board's three columns - the page's panel on the
// left, the board at the main board's side in the centre, the player bars and the controls on the right - and holds the
// window's height while it is mounted. PuzzleBoard with sidePx takes the game board's look (frame, coordinates).

import {act, fireEvent, render, renderHook, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {MainBoardColumn, MainBoardLayout} from '../MainBoardLayout';
import {PuzzleBoard} from '../../puzzles/PuzzleBoard';
import {useMainBoardSide} from '../../chessboard/hooks/useMainBoardSide';
import {isSingleScreenPath, useSingleScreen} from '../../nav/singleScreen';
import {setLanguage} from '../../../i18n';

const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';

afterEach(() => setLanguage('en'));

function shell(onMove = vi.fn(), orientation: 'white' | 'black' = 'white') {
    return render(
        <MainBoardLayout orientation={orientation} left={<p>Task text</p>} right={<button type="button">Skip</button>}
                         board={(sidePx) => (
                             <PuzzleBoard sidePx={sidePx} fen={START} orientation={orientation} interactive onMove={onMove}/>
                         )}/>,
    );
}

describe('useMainBoardSide with something beside the board', () => {
    afterEach(() => vi.unstubAllGlobals());

    it('keeps the evaluation bar\'s room out of the row beside the side columns (1366 px laptop: 516 px row)', () => {
        vi.stubGlobal('innerWidth', 1366);
        vi.stubGlobal('innerHeight', 768);
        const plain = renderHook(() => useMainBoardSide()).result.current.sidePx;
        const beside = renderHook(() => useMainBoardSide(32)).result.current.sidePx;
        expect(plain).toBeLessThanOrEqual(1366 - 850);
        expect(beside).toBeLessThanOrEqual(1366 - 850 - 32);
        expect(plain - beside).toBeGreaterThanOrEqual(26);
    });
});

describe('MainBoardLayout', () => {
    it('a board nobody plays as the player names the bars White and Black', () => {
        render(<MainBoardLayout orientation="white" players="sides" left={null} right={null}
                                board={(sidePx) => <PuzzleBoard sidePx={sidePx} fen={START} orientation="white" interactive={false} onMove={vi.fn()}/>}/>);
        expect(screen.getByText('White')).toBeInTheDocument();
        expect(screen.getByText('Black')).toBeInTheDocument();
        expect(screen.queryByText('You (White)')).toBeNull();
    });

    it('a hosting page\'s column stands above a game still loading, then once inside the game\'s shell', () => {
        const page = (loaded: boolean) => (
            <MainBoardColumn content={<h1>Trainer title</h1>}>
                {loaded ? (
                    <MainBoardLayout orientation="white" left={<p>Game part</p>} right={null}
                                     board={(sidePx) => <PuzzleBoard sidePx={sidePx} fen={START} orientation="white" interactive={false} onMove={vi.fn()}/>}/>
                ) : <p>Loading…</p>}
            </MainBoardColumn>
        );
        const {rerender} = render(page(false));
        expect(screen.getByTestId('main-board-column-unhosted')).toHaveTextContent('Trainer title');
        rerender(page(true));
        expect(screen.getAllByText('Trainer title')).toHaveLength(1);
        expect(screen.getByTestId('main-board-left')).toHaveTextContent('Trainer title');
        expect(screen.queryByTestId('main-board-column-unhosted')).toBeNull();
        rerender(page(false));
        expect(screen.getByTestId('main-board-column-unhosted')).toHaveTextContent('Trainer title');
    });

    it('lays out the page panel, the board and the controls with the player bars, as the game hall does', () => {
        shell();
        expect(screen.getByTestId('main-board-left')).toHaveTextContent('Task text');
        expect(screen.getByTestId('main-board-right')).toHaveTextContent('Skip');
        expect(screen.getByTestId('board-column')).toContainElement(screen.getByTestId('puzzle-board'));
        // The opponent's bar and the player's own: the right panel's first and last rows (or above/below the board).
        expect(screen.getByText('Opponent (Black)')).toBeInTheDocument();
        expect(screen.getByText('You (White)')).toBeInTheDocument();
    });

    it('names the sides from Black\'s seat and in Ukrainian', () => {
        setLanguage('uk');
        shell(vi.fn(), 'black');
        expect(screen.getByText('Суперник (білі)')).toBeInTheDocument();
        expect(screen.getByText('Ви (чорні)')).toBeInTheDocument();
    });

    it('draws the board with the game board\'s look at the side the shell gives it, and moves on it', () => {
        const onMove = vi.fn();
        shell(onMove);
        const board = screen.getByTestId('puzzle-board');
        expect(board).toHaveAttribute('data-main-board', 'true');
        expect(board.className).toContain('rounded-xl');
        const box = board.parentElement as HTMLElement;
        expect(board.style.width).toBe(box.style.width);
        // Coordinates on the edge squares, as on the game board: the ranks on the a-file, the files on the first rank.
        expect(document.querySelector('[data-square="a1"]')).toHaveTextContent(/1/);
        expect(document.querySelector('[data-square="h1"]')).toHaveTextContent(/h/);
        act(() => {
            fireEvent.click(document.querySelector('[data-square="e2"]') as HTMLElement);
        });
        act(() => {
            fireEvent.click(document.querySelector('[data-square="e4"]') as HTMLElement);
        });
        expect(onMove).toHaveBeenCalledWith('e2e4');
    });

    it('a board outside the shell keeps its own look', () => {
        render(<PuzzleBoard fen={START} orientation="white" interactive onMove={vi.fn()}/>);
        expect(screen.getByTestId('puzzle-board')).not.toHaveAttribute('data-main-board');
        expect(document.querySelector('[data-square="a1"]')).not.toHaveTextContent(/1/);
    });
});

describe('singleScreen', () => {
    it('knows the fixed board routes', () => {
        expect(['/', '/challenge/x', '/correspondence/3', '/game/5', '/library/game/7', '/import/game/2']
            .every(isSingleScreenPath)).toBe(true);
        expect(['/exam', '/puzzles', '/arenas'].some(isSingleScreenPath)).toBe(false);
    });

    it('a page showing the shell holds the screen only while the shell is mounted', () => {
        const {result} = renderHook(() => useSingleScreen('/exam'));
        expect(result.current).toBe(false);
        const view = shell();
        expect(result.current).toBe(true);
        view.unmount();
        expect(result.current).toBe(false);
    });
});
