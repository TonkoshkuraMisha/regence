// --- FILE: frontend/src/test/cards.ts ---
// A click on a clickable card (ui/Card.tsx with onClick) in page tests, made the way a player makes it: on the card's title
// button. The card itself is a block since task 39.183, and jsdom has no layout, so the button's area does not stretch over
// the card as it does in a browser: a click on the card's own element would reach no handler.

import {fireEvent, within} from '@testing-library/react';

/** Presses a clickable card: its one button, the title. */
export function clickCard(card: HTMLElement): void {
    fireEvent.click(within(card).getByRole('button'));
}
