// "Your challenge" card (OwnChallengeCard): the player's name and lobby rating, to whom, the terms with the category,
// the waiting time running from the moment of the challenge, and the cancel button only when the caller can cancel.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {OwnChallengeCard} from '../OwnChallengeCard';

const LOBBY = {target: null, baseMs: 600000, incrementMs: 5000, rated: false, since: 0};

describe('OwnChallengeCard', () => {
    beforeEach(() => {
        vi.useFakeTimers();
        vi.setSystemTime(65_000);
    });
    afterEach(() => vi.useRealTimers());

    it('shows the lobby challenge as the others see it and the waiting time', () => {
        render(<OwnChallengeCard username="Kosh" rating={1512} challenge={LOBBY} onCancel={vi.fn()}/>);
        expect(screen.getByTestId('own-challenge-who')).toHaveTextContent('Kosh (1512) in the lobby');
        expect(screen.getByTestId('own-challenge-terms')).toHaveTextContent('10 min + 5 sec/move · Rapid · Casual');
        expect(screen.getByTestId('own-challenge-waited')).toHaveTextContent('1:05');
        act(() => { vi.advanceTimersByTime(10_000); });
        expect(screen.getByTestId('own-challenge-waited')).toHaveTextContent('1:15');
    });

    it('a direct challenge names the opponent; cancel is there only when it can be done', () => {
        const onCancel = vi.fn();
        const {rerender} = render(<OwnChallengeCard username="Kosh" rating={null} challenge={{...LOBBY, target: 'friend'}}/>);
        expect(screen.getByTestId('own-challenge-who')).toHaveTextContent('Kosh challenges friend');
        expect(screen.queryByTestId('own-challenge-cancel')).toBeNull();
        rerender(<OwnChallengeCard username="Kosh" rating={1500} challenge={LOBBY} onCancel={onCancel}/>);
        fireEvent.click(screen.getByTestId('own-challenge-cancel'));
        expect(onCancel).toHaveBeenCalledTimes(1);
    });

    it('a bot is offered only after 30 s of an open lobby challenge, never for a direct one (task 41.14)', () => {
        vi.setSystemTime(29_000);
        const onPlayBot = vi.fn();
        const {rerender} = render(<OwnChallengeCard username="Kosh" rating={null} challenge={LOBBY} onPlayBot={onPlayBot}/>);
        expect(screen.queryByTestId('own-challenge-play-bot')).toBeNull();
        act(() => { vi.advanceTimersByTime(1_000); });
        fireEvent.click(screen.getByTestId('own-challenge-play-bot'));
        expect(onPlayBot).toHaveBeenCalledTimes(1);
        rerender(<OwnChallengeCard username="Kosh" rating={null} challenge={{...LOBBY, target: 'friend'}} onPlayBot={onPlayBot}/>);
        expect(screen.queryByTestId('own-challenge-bot-offer')).toBeNull();
    });
});
