// The board's status line (task 48.13, step 56): any status as text; the opponent's draw offer adds "Accept" and
// "Decline", and the early arena draw warning only when it is given.

import {fireEvent, render, screen} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {BoardStatusBanner} from '../BoardStatusBanner';
import {renderStatus, status} from '../status';
import {t} from '../../../i18n';

describe('BoardStatusBanner', () => {
    it('shows a plain status with no draw buttons and no warning', () => {
        const plain = status('status.botAborted');
        render(<BoardStatusBanner status={plain} earlyDrawMoves={3} onAcceptDraw={vi.fn()} onDeclineDraw={vi.fn()}/>);
        expect(screen.getByText(renderStatus(plain, t))).toBeTruthy();
        expect(screen.queryByRole('button')).toBeNull();
        expect(screen.queryByTestId('early-draw-warning-offer')).toBeNull();
    });

    it('a draw offer gets Accept and Decline, and the warning only with the moves still needed', () => {
        const onAccept = vi.fn();
        const onDecline = vi.fn();
        const offer = status('status.drawOffered');
        const {rerender} = render(<BoardStatusBanner status={offer} earlyDrawMoves={null} onAcceptDraw={onAccept} onDeclineDraw={onDecline}/>);
        expect(screen.queryByTestId('early-draw-warning-offer')).toBeNull();
        fireEvent.click(screen.getByRole('button', {name: t('common.accept')}));
        fireEvent.click(screen.getByRole('button', {name: t('common.decline')}));
        expect(onAccept).toHaveBeenCalledTimes(1);
        expect(onDecline).toHaveBeenCalledTimes(1);
        rerender(<BoardStatusBanner status={offer} earlyDrawMoves={4} onAcceptDraw={onAccept} onDeclineDraw={onDecline}/>);
        expect(screen.getByTestId('early-draw-warning-offer').textContent).toBe(t('controls.earlyArenaDraw', {moves: 4}));
    });
});
