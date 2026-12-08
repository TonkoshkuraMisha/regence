// --- FILE: frontend/src/components/social/__tests__/AttachmentCard.test.tsx ---
// The game card of a direct message or a feed post (task 45.1): a side the server hid - a child the reader may not see,
// sent as a null name with <side>_hidden - reads "Hidden player"; an ordinary card still shows both names.

import {render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {describe, expect, it} from 'vitest';
import {AttachmentCard} from '../AttachmentCard';
import type {Attachment} from '../../../services/messages';

function card(attachment: Attachment) {
    render(<MemoryRouter><AttachmentCard attachment={attachment}/></MemoryRouter>);
    return screen.getByTestId(`attachment-${attachment.kind}`);
}

describe('AttachmentCard', () => {
    it('shows a hidden child as "Hidden player" next to the other name', () => {
        const game = card({kind: 'game', ref: '7', public_id: 'k3vq8mx2rt', white: 'adult', black: null,
            white_hidden: false, black_hidden: true, result: '0-1', status: 'COMPLETED'});
        expect(game).toHaveTextContent('adult — Hidden player · 0-1');
        expect(game.querySelector('a')).toHaveAttribute('href', '/game/k3vq8mx2rt');
    });

    it('keeps both names on an ordinary card', () => {
        expect(card({kind: 'game', ref: '8', white: 'me', black: 'magnus', result: '1-0'}))
            .toHaveTextContent('me — magnus · 1-0');
    });
});
