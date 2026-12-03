// The opponent left (task 41.4): the claim buttons appear only once claim_after_ms has passed (fake timers - "what is on
// screen at second 29 and second 30"), then a claim is sent once and the automatic win countdown is shown.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {OpponentGonePanel} from '../OpponentGonePanel';

const START = new Date('2026-12-04T02:00:00Z').getTime();

beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(START);
});
afterEach(() => vi.useRealTimers());

describe('OpponentGonePanel', () => {
    it('no buttons before the threshold, the buttons from the threshold on, a claim is sent once', () => {
        const onClaim = vi.fn();
        render(<OpponentGonePanel gone={{gameId: 5, since: START, claimAfterMs: 30_000, maxWaitMs: 180_000}} onClaim={onClaim}/>);
        expect(screen.getByTestId('opponent-gone')).toHaveTextContent('In 30 s you may claim the game');
        act(() => vi.advanceTimersByTime(29_000));
        expect(screen.queryByTestId('claim-win')).toBeNull();
        expect(screen.getByTestId('opponent-gone')).toHaveTextContent('In 1 s');
        act(() => vi.advanceTimersByTime(1_000));
        expect(screen.getByTestId('opponent-gone')).toHaveTextContent('in 150 s the win is yours automatically');
        fireEvent.click(screen.getByTestId('claim-win'));
        expect(onClaim).toHaveBeenCalledWith('win');
        expect(screen.getByTestId('claim-draw')).toBeDisabled();
        fireEvent.click(screen.getByTestId('claim-draw'));
        expect(onClaim).toHaveBeenCalledTimes(1);
        act(() => vi.advanceTimersByTime(3_000));  // refused (the game goes on): the buttons come back
        expect(screen.getByTestId('claim-draw')).not.toBeDisabled();
    });

    it('rapid and classical wait 60 s', () => {
        render(<OpponentGonePanel gone={{gameId: 5, since: START, claimAfterMs: 60_000, maxWaitMs: 180_000}} onClaim={vi.fn()}/>);
        act(() => vi.advanceTimersByTime(45_000));
        expect(screen.queryByTestId('claim-win')).toBeNull();
        act(() => vi.advanceTimersByTime(15_000));
        expect(screen.getByTestId('claim-draw')).toBeInTheDocument();
    });
});
