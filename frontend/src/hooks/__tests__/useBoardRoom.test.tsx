// The room of a board that is as wide as its page (hooks/useBoardRoom.ts): unknown without ResizeObserver, so the board
// fills its room as before; measured once it is laid out and again on each resize; an element of no width counts as
// not laid out; the observer goes away with the board.

import {act, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it} from 'vitest';
import {useBoardRoom} from '../useBoardRoom';
import {installResizeObserver} from '../../test/resizeObserver';
import type {FakeRoom} from '../../test/resizeObserver';

function Room() {
    const [ref, width] = useBoardRoom();
    return <div ref={ref} data-testid="room">{width === null ? 'unknown' : String(width)}</div>;
}

let fake: FakeRoom | null = null;

afterEach(() => {
    fake?.restore();
    fake = null;
});

describe('useBoardRoom', () => {
    it('is unknown where ResizeObserver is missing (jsdom), so a board fills its room as before', () => {
        render(<Room/>);
        expect(screen.getByTestId('room')).toHaveTextContent('unknown');
    });

    it('reads the width of the room, fractions kept, and follows each resize', () => {
        fake = installResizeObserver(517.6);
        render(<Room/>);
        expect(screen.getByTestId('room')).toHaveTextContent('517.6');
        act(() => fake?.resize(400));
        expect(screen.getByTestId('room')).toHaveTextContent('400');
    });

    it('an element of no width is not laid out yet: unknown, not a board of nothing', () => {
        fake = installResizeObserver(0);
        render(<Room/>);
        expect(screen.getByTestId('room')).toHaveTextContent('unknown');
        act(() => fake?.resize(320));
        expect(screen.getByTestId('room')).toHaveTextContent('320');
    });

    it('stops observing when the board goes away', () => {
        fake = installResizeObserver(300);
        const {unmount} = render(<Room/>);
        expect(fake.connected()).toBe(1);
        unmount();
        expect(fake.connected()).toBe(0);
    });
});
