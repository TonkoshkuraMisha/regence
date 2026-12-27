// The measured board fit (useBoardHeightFit.ts): the board and what stands under it in its own column end inside the
// window. The first case is the owner's report: the analysis page (bars above and below the board) cut the board at the
// window bottom. Layout boxes are stubbed (jsdom has no layout); the styles are real.

import {afterEach, describe, expect, it} from 'vitest';
import {BOARD_BOTTOM_SLACK_PX, boardHeightFit, measureBoard} from '../hooks/useBoardHeightFit';

/** An element with inline styles and a stubbed box (top and height in viewport px). */
function box(style: string, top: number, height: number, children: HTMLElement[] = []): HTMLElement {
    const el = document.createElement('div');
    el.setAttribute('style', style);
    el.getBoundingClientRect = () => ({top, bottom: top + height, height, left: 0, right: 100, width: 100, x: 0, y: top, toJSON: () => ({})});
    children.forEach((child) => el.appendChild(child));
    return el;
}

const JSDOM_HEIGHT = window.innerHeight;
const setWindowHeight = (height: number) => Object.defineProperty(window, 'innerHeight', {value: height, configurable: true});

afterEach(() => {
    document.body.innerHTML = '';
    setWindowHeight(JSDOM_HEIGHT);
});

describe('boardHeightFit', () => {
    it('subtracts the board top, what is under the board and the slack from the limit', () => {
        expect(boardHeightFit({limitBottom: 900, boardTop: 250, below: 66})).toBe(900 - 250 - 66 - BOARD_BOTTOM_SLACK_PX);
    });
});

describe('measureBoard', () => {
    it('the analysis page: bars above and below the board in a column beside the panels', () => {
        // <main> scrolls and ends at the window bottom (900); the board column stands in a row with the side panel.
        setWindowHeight(900);
        const board = box('', 250, 830);
        const column = box('display:flex;flex-direction:column;row-gap:10px', 180, 830 + 132, [
            box('', 180, 56), board, box('', 1090, 56),
        ]);
        const row = box('display:flex;flex-direction:row', 180, 962, [column, box('', 180, 720)]);
        const main = box('overflow-y:auto;padding-bottom:6px', 53, 847, [row]);
        document.body.appendChild(main);

        const layout = measureBoard(board);
        expect(layout).toEqual({limitBottom: 900 - 6, boardTop: 250, below: 56 + 10});
        // The fitted board leaves the bottom bar on screen.
        expect(layout.boardTop + boardHeightFit(layout) + layout.below).toBeLessThanOrEqual(900 - 6);
    });

    it('a stacked phone layout: only the controls attached to the board count, not the panels further down', () => {
        const board = box('', 120, 340);
        const column = box('display:flex;flex-direction:column;row-gap:8px', 120, 400, [board, box('', 468, 52)]);
        const page = box('display:block', 100, 1400, [column, box('', 520, 900)]);
        const main = box('overflow-y:auto', 53, 727, [page]);
        document.body.appendChild(main);

        expect(measureBoard(board).below).toBe(52 + 8);
    });

    it('a wrapper around the board alone (the room of useBoardRoom) is passed: the controls under it count (task 39.187)', () => {
        // The memory trainer below lg: the board's room, the palette and the button stacked in one column, no row.
        const board = box('', 120, 340);
        const room = box('', 120, 340, [board]);
        const column = box('display:flex;flex-direction:column;row-gap:8px', 120, 452, [room, box('', 468, 48), box('', 524, 40)]);
        const page = box('display:block', 100, 1400, [column, box('', 580, 900)]);
        document.body.appendChild(box('overflow-y:auto', 53, 727, [page]));

        expect(measureBoard(board).below).toBe(48 + 8 + 40 + 8);
    });

    it('an overlay in the room leaves it a wrapper around the board alone (task 39.187)', () => {
        const board = box('', 120, 340);
        const room = box('', 120, 340, [board, box('position:absolute', 120, 340)]);
        const column = box('display:flex;flex-direction:column;row-gap:8px', 120, 400, [room, box('', 468, 52)]);
        const page = box('display:block', 100, 1400, [column, box('', 520, 900)]);
        document.body.appendChild(box('overflow-y:auto', 53, 727, [page]));

        expect(measureBoard(board).below).toBe(52 + 8);
    });

    it('a rounded wrapper with hidden overflow is not taken for the scroller', () => {
        const board = box('', 100, 500);
        const clip = box('overflow:hidden', 100, 500, [board]);
        const row = box('display:flex;flex-direction:row', 100, 500, [clip, box('', 100, 300)]);
        document.body.appendChild(row);

        expect(measureBoard(board).limitBottom).toBe(window.innerHeight);
    });
});
