// The bar of queued premoves (task 48.13, step 53): every premove of the queue with its promotion piece, and "Cancel"
// asks to drop the queue.

import {fireEvent, render, screen} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {PremoveBar} from '../PremoveBar';
import {t} from '../../../i18n';

describe('PremoveBar', () => {
    it('lists the queue in order, with a promotion piece, and cancels on the button', () => {
        const onCancel = vi.fn();
        render(<PremoveBar premoves={[{from: 'e2', to: 'e4'}, {from: 'a7', to: 'a8', promotion: 'q'}]} onCancel={onCancel}/>);
        const first = t('controls.premove', {from: 'e2', to: 'e4', promotion: ''});
        const second = t('controls.premove', {from: 'a7', to: 'a8', promotion: t('controls.premovePromotion', {piece: 'Q'})});
        expect(screen.getByTestId('premove-queue').textContent).toBe(`${first} · ${second}`);
        fireEvent.click(screen.getByRole('button', {name: t('common.cancel')}));
        expect(onCancel).toHaveBeenCalledTimes(1);
    });
});
