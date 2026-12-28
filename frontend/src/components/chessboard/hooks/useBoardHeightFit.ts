// --- FILE: frontend/src/components/chessboard/hooks/useBoardHeightFit.ts ---
// The largest board side that keeps the board, and the controls attached under it, inside the window: measured on the
// real page instead of assumed. Product rule (owner): a screen with a board for playing or analysis never needs
// scrolling to see the board. Before, only the game page computed the height (fixed constants in boardUtils), and every
// other board page was bounded by width alone, so the analysis page, studies, tools, the repertoire editor and others
// cut the board at the window bottom on common laptop screens.
//
// How it is measured (boardHeightFit + the DOM walk in measureBoard):
// * the limit is the bottom of the nearest scrolling ancestor (the page's <main>) or of the window, minus its padding;
// * the board's top is taken as if the scroller were at its top (scroll position does not change the fit);
// * "below" is what stands under the board in its own column: walking up from the board, every column-direction
//   ancestor adds the later siblings (with the gap) and its bottom padding, until the first row-direction ancestor (the
//   column ends there; side panels are beside the board, not under it). A row that holds nothing beside the column (the
//   page's <main>, a row of one child that only centres it) is a wrapper, not a row: below the wide layout the board
//   page stacks its panels under the board inside such a <main>, and taking it for a row counted the panels as under
//   the board and made the board 312 px on a 1180 x 820 window (task 48.41). If the walk reaches the scroller without a row
//   ancestor (a phone or tablet layout where panels are stacked under the board), only the board's own column counts:
//   its first ancestor that holds more than the board - a wrapper around the board alone, such as the room of
//   hooks/useBoardRoom.ts, is passed with its padding (task 39.187) - while the stacked panels further down are the rest
//   of the page and may scroll.
// Re-measured on window resize and whenever the board's ancestors change size.

import {useLayoutEffect, useState} from 'react';

/** A measured cap never makes a board smaller than this, px: on a very short window the page scrolls instead. */
export const BOARD_MIN_SIDE_PX = 200;

/** Air left under the board column, px. */
export const BOARD_BOTTOM_SLACK_PX = 8;

/** What the fit is computed from (CSS px, viewport coordinates with the scroller at its top). */
export interface BoardFitLayout {
    /** Lowest visible y for the board column: the scroller's bottom minus its padding, or the window height. */
    limitBottom: number;
    /** Top of the board. */
    boardTop: number;
    /** Height of what stands under the board in its column (controls, bars, gaps, paddings). */
    below: number;
}

/** Largest board side that keeps the board and what is under it inside the limit (pure). */
export function boardHeightFit({limitBottom, boardTop, below}: BoardFitLayout): number {
    return Math.floor(limitBottom - boardTop - below - BOARD_BOTTOM_SLACK_PX);
}

const px = (value: string) => Number.parseFloat(value) || 0;

/** A scrolling container. `hidden` is not one: it is mostly rounded wrappers that only clip their own content. */
function scrolls(el: Element): boolean {
    const overflowY = getComputedStyle(el).overflowY;
    return overflowY === 'auto' || overflowY === 'scroll';
}

function isColumn(style: CSSStyleDeclaration): boolean {
    if (style.display.includes('flex')) return style.flexDirection.startsWith('column');
    if (style.display.includes('grid')) return style.gridTemplateColumns.trim().split(/\s+/).length <= 1;
    return true;
}

/** Height an element takes in the flow: 0 for a hidden one and for an overlay (absolute or fixed). */
function flowHeight(el: Element): number {
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.position === 'absolute' || style.position === 'fixed') return 0;
    return el.getBoundingClientRect().height;
}

/** Height of the in-flow siblings after `node` (with the gap between them). */
function siblingsBelow(node: Element, gap: number): number {
    let total = 0;
    for (let sib = node.nextElementSibling; sib; sib = sib.nextElementSibling) {
        const height = flowHeight(sib);
        if (height > 0) total += height + gap;
    }
    return total;
}

/** Whether `node` is all its parent holds in the flow: the parent is then a wrapper around it, not a column with more. */
function aloneInParent(node: Element): boolean {
    const parent = node.parentElement;
    return parent !== null && Array.from(parent.children).every((child) => child === node || flowHeight(child) === 0);
}

/** Measures the page around `board` (see the module description). */
export function measureBoard(board: HTMLElement): BoardFitLayout {
    let scroller: Element | null = board.parentElement;
    while (scroller && scroller !== document.body && !scrolls(scroller)) scroller = scroller.parentElement;
    const scrollerEl = scroller && scroller !== document.body ? scroller : null;

    let below = 0;
    // The board's own column, for a layout without a row: the wrappers around the board alone and the first parent
    // that holds more.
    let ownColumn = 0;
    let ownColumnFound = false;
    let reachedRow = false;
    for (let node: Element = board; node.parentElement && node.parentElement !== scrollerEl; node = node.parentElement) {
        const parent = node.parentElement;
        const style = getComputedStyle(parent);
        if (!isColumn(style) && !aloneInParent(node)) {
            reachedRow = true;
            break;
        }
        const add = siblingsBelow(node, px(style.rowGap)) + px(style.paddingBottom) + px(style.borderBottomWidth);
        if (!ownColumnFound) {
            ownColumn += add;
            ownColumnFound = !aloneInParent(node);
        }
        below += add;
    }
    if (!reachedRow) below = ownColumn;

    const scrollTop = scrollerEl ? scrollerEl.scrollTop : window.scrollY;
    let limitBottom = window.innerHeight;
    if (scrollerEl) {
        const rect = scrollerEl.getBoundingClientRect();
        limitBottom = Math.min(limitBottom, rect.bottom - px(getComputedStyle(scrollerEl).paddingBottom));
    }
    return {limitBottom, boardTop: board.getBoundingClientRect().top + scrollTop, below};
}

/**
 * The largest board side that fits (see the module description). Returns the fit (null until measured; the caller caps
 * its own size with it) and a callback ref for the board element: the measurement starts whenever the board appears,
 * also when it is rendered later than the page (after loading).
 */
export function useBoardHeightFit(): [number | null, (el: HTMLElement | null) => void] {
    const [fit, setFit] = useState<number | null>(null);
    const [board, setBoard] = useState<HTMLElement | null>(null);
    useLayoutEffect(() => {
        if (!board) return;
        const measure = () => {
            const next = boardHeightFit(measureBoard(board));
            // Equal values keep the state, so a measurement never re-renders the page by itself.
            setFit((prev) => (prev === next ? prev : next));
        };
        measure();
        window.addEventListener('resize', measure);
        const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure);
        for (let node = board.parentElement; observer && node && node !== document.body; node = node.parentElement) {
            observer.observe(node);
        }
        return () => {
            window.removeEventListener('resize', measure);
            observer?.disconnect();
        };
    }, [board]);
    return [fit, setBoard];
}
