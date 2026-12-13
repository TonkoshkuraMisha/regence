// --- FILE: frontend/src/components/chessboard/hooks/__tests__/useBoardSize.test.ts ---
// The board side hook (task 48.13): the saved side, the size slider, stretching by the corner within the bounds and the
// double click back to the default. Window size is set per test, localStorage is cleared after each.

import {act, renderHook} from '@testing-library/react';
import type {MouseEvent as ReactMouseEvent, PointerEvent as ReactPointerEvent} from 'react';
import {afterEach, beforeEach, describe, expect, it} from 'vitest';
import {BOARD_SIZE_STORAGE_KEY, MIN_BOARD_SIZE, getMaxViewportBoardSize} from '../../boardUtils';
import {useBoardSize} from '../useBoardSize';

const pointer = (x: number, y: number) =>
    ({clientX: x, clientY: y, preventDefault() {}, stopPropagation() {}}) as unknown as ReactPointerEvent;

function setWindow(width: number, height: number) {
    Object.defineProperty(window, 'innerWidth', {configurable: true, value: width});
    Object.defineProperty(window, 'innerHeight', {configurable: true, value: height});
}

beforeEach(() => setWindow(1536, 864));
afterEach(() => localStorage.clear());

describe('useBoardSize', () => {
    it('starts from the side saved by hand, otherwise from the largest that fits', () => {
        expect(renderHook(() => useBoardSize()).result.current.boardSize).toBe(getMaxViewportBoardSize());
        localStorage.setItem(BOARD_SIZE_STORAGE_KEY, String(MIN_BOARD_SIZE + 10));
        expect(renderHook(() => useBoardSize()).result.current.boardSize).toBe(MIN_BOARD_SIZE + 10);
    });

    it('the slider sets and saves the side', () => {
        const {result} = renderHook(() => useBoardSize());
        act(() => result.current.onBoardSizeChange(MIN_BOARD_SIZE + 20));
        expect(result.current.boardSize).toBe(MIN_BOARD_SIZE + 20);
        expect(localStorage.getItem(BOARD_SIZE_STORAGE_KEY)).toBe(String(MIN_BOARD_SIZE + 20));
    });

    it('stretching by the corner follows the pointer within the bounds and ends on release', () => {
        localStorage.setItem(BOARD_SIZE_STORAGE_KEY, String(MIN_BOARD_SIZE + 100));
        const {result} = renderHook(() => useBoardSize());
        act(() => result.current.onResizePointerDown(pointer(100, 100)));
        expect(result.current.isResizing).toBe(true);
        expect(document.body.style.cursor).toBe('nwse-resize');

        act(() => window.dispatchEvent(new PointerEvent('pointermove', {clientX: 80, clientY: 60})));
        expect(result.current.boardSize).toBe(MIN_BOARD_SIZE + 70);          // the average of -20 and -40
        act(() => window.dispatchEvent(new PointerEvent('pointermove', {clientX: -900, clientY: -900})));
        expect(result.current.boardSize).toBe(MIN_BOARD_SIZE);
        act(() => window.dispatchEvent(new PointerEvent('pointermove', {clientX: 5000, clientY: 5000})));
        expect(result.current.boardSize).toBe(getMaxViewportBoardSize());

        act(() => window.dispatchEvent(new PointerEvent('pointerup')));
        expect(result.current.isResizing).toBe(false);
        expect(document.body.style.cursor).toBe('');
    });

    it('a double click on the corner returns the default side', () => {
        localStorage.setItem(BOARD_SIZE_STORAGE_KEY, String(MIN_BOARD_SIZE));
        const {result} = renderHook(() => useBoardSize());
        act(() => result.current.onResizeDoubleClick(pointer(0, 0) as unknown as ReactMouseEvent));
        expect(result.current.boardSize).toBe(getMaxViewportBoardSize());
        expect(localStorage.getItem(BOARD_SIZE_STORAGE_KEY)).toBeNull();
    });

    it('follows the window when it changes', () => {
        const {result} = renderHook(() => useBoardSize());
        const before = result.current.boardSize;
        act(() => {
            setWindow(900, 600);
            window.dispatchEvent(new Event('resize'));
        });
        expect(result.current.boardSize).toBe(getMaxViewportBoardSize());
        expect(result.current.boardSize).toBeLessThan(before);
    });
});
