// Closing on a press outside (hooks/useClickOutside.ts).
import {fireEvent, render, screen} from '@testing-library/react';
import {useRef} from 'react';
import {describe, expect, it, vi} from 'vitest';
import {useClickOutside} from '../useClickOutside';

function Probe({onOutside, active}: { onOutside: () => void; active?: boolean }) {
    const ref = useRef<HTMLDivElement>(null);
    useClickOutside(ref, onOutside, active);
    return (
        <div>
            <div ref={ref} data-testid="inside"><span data-testid="child">x</span></div>
            <p data-testid="outside">y</p>
        </div>
    );
}

describe('useClickOutside', () => {
    it('a press outside calls it; inside, or on a child, does not', () => {
        const onOutside = vi.fn();
        render(<Probe onOutside={onOutside}/>);
        fireEvent.mouseDown(screen.getByTestId('inside'));
        fireEvent.mouseDown(screen.getByTestId('child'));
        expect(onOutside).not.toHaveBeenCalled();
        fireEvent.mouseDown(screen.getByTestId('outside'));
        expect(onOutside).toHaveBeenCalledTimes(1);
    });

    it('inactive - no call; the latest callback is the one called', () => {
        const first = vi.fn();
        const second = vi.fn();
        const {rerender} = render(<Probe onOutside={first} active={false}/>);
        fireEvent.mouseDown(screen.getByTestId('outside'));
        expect(first).not.toHaveBeenCalled();
        rerender(<Probe onOutside={second} active/>);
        fireEvent.mouseDown(screen.getByTestId('outside'));
        expect(first).not.toHaveBeenCalled();
        expect(second).toHaveBeenCalledTimes(1);
    });

    it('the listener goes away with the component', () => {
        const onOutside = vi.fn();
        const {unmount} = render(<Probe onOutside={onOutside}/>);
        unmount();
        fireEvent.mouseDown(document.body);
        expect(onOutside).not.toHaveBeenCalled();
    });
});
