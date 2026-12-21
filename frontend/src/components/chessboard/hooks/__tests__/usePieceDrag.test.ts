// Dragging a piece (task 48.13, step 24): the square at a point by the board's box, on a normal and a flipped board and
// outside the field; the pointer followed while dragging; the release reporting the square under the pointer (by its
// data-square element, else by the coordinates) and ending the drag; no listeners when nothing is dragged.

import {act, renderHook} from '@testing-library/react';
import {useState} from 'react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {squareAtPoint, usePieceDrag, type PieceDrag} from '../usePieceDrag';

const BOX = {left: 100, top: 50, width: 800, height: 800};      // squares of 100 px
const PAWN = {type: 'p', color: 'w'};

function pointer(type: string, x: number, y: number) {
    const event = new Event(type) as PointerEvent;
    Object.assign(event, {clientX: x, clientY: y});
    window.dispatchEvent(event);
}

function setup(start: PieceDrag | null, flipped = false) {
    const onRelease = vi.fn();
    const board = document.createElement('div');
    board.getBoundingClientRect = () => ({...BOX, right: 900, bottom: 850, x: 100, y: 50, toJSON: () => ({})}) as DOMRect;
    const view = renderHook(() => {
        const [drag, setDrag] = useState<PieceDrag | null>(start);
        usePieceDrag({drag, setDrag, boardRef: {current: board}, flipped, onRelease});
        return drag;
    });
    return {...view, onRelease};
}

afterEach(() => {
    Reflect.deleteProperty(document, 'elementsFromPoint');
});

describe('squareAtPoint', () => {
    it('finds the square by the coordinates inside the board', () => {
        expect(squareAtPoint(150, 100, BOX, false)).toBe('a8');
        expect(squareAtPoint(850, 800, BOX, false)).toBe('h1');
        expect(squareAtPoint(450, 420, BOX, false)).toBe('d5');
        expect(squareAtPoint(450, 450, BOX, false)).toBe('d4');
    });

    it('a flipped board has h1 at the top left', () => {
        expect(squareAtPoint(150, 100, BOX, true)).toBe('h1');
        expect(squareAtPoint(850, 800, BOX, true)).toBe('a8');
    });

    it('a point off the playing field is no square', () => {
        expect(squareAtPoint(99, 100, BOX, false)).toBeNull();
        expect(squareAtPoint(150, 851, BOX, false)).toBeNull();
    });
});

describe('usePieceDrag', () => {
    it('follows the pointer and outlines the square under it', () => {
        const square = document.createElement('div');
        square.setAttribute('data-square', 'e4');
        Object.assign(document, {elementsFromPoint: () => [square]});
        const {result} = setup({from: 'e2', piece: PAWN, x: 0, y: 0});
        act(() => pointer('pointermove', 520, 470));
        expect(result.current).toMatchObject({from: 'e2', x: 520, y: 470, over: 'e4'});
    });

    it('a release over a square element reports it and ends the drag', () => {
        const square = document.createElement('div');
        square.setAttribute('data-square', 'e4');
        Object.assign(document, {elementsFromPoint: () => [document.body, square]});
        const {result, onRelease} = setup({from: 'e2', piece: PAWN, x: 0, y: 0});
        act(() => pointer('pointerup', 520, 470));
        expect(onRelease).toHaveBeenCalledWith('e2', 'e4');
        expect(result.current).toBeNull();
    });

    it('a release over another layer finds the square by the coordinates; a cancelled pointer ends the drag too', () => {
        Object.assign(document, {elementsFromPoint: () => [document.body]});
        const {result, onRelease} = setup({from: 'e2', piece: PAWN, x: 0, y: 0}, true);
        act(() => pointer('pointercancel', 150, 100));
        expect(onRelease).toHaveBeenCalledWith('e2', 'h1');
        expect(result.current).toBeNull();
    });

    it('a release off the board reports no square', () => {
        const {onRelease} = setup({from: 'e2', piece: PAWN, x: 0, y: 0});
        act(() => pointer('pointerup', 10, 10));
        expect(onRelease).toHaveBeenCalledWith('e2', null);
    });

    it('nothing is listened to while no piece is dragged', () => {
        const {onRelease} = setup(null);
        act(() => pointer('pointerup', 520, 470));
        expect(onRelease).not.toHaveBeenCalled();
    });
});
