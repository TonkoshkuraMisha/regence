// The cover of a paused bot game (task 48.13, step 54): it says the game is paused and "Resume" asks to go on.

import {fireEvent, render, screen} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {BotPausedOverlay} from '../BotPausedOverlay';
import {t} from '../../../i18n';

describe('BotPausedOverlay', () => {
    it('says the game is paused and resumes on the button', () => {
        const onResume = vi.fn();
        render(<BotPausedOverlay onResume={onResume}/>);
        expect(screen.getByTestId('bot-paused-overlay').textContent).toContain(t('controls.pausedTitle'));
        fireEvent.click(screen.getByTestId('bot-resume'));
        expect(onResume).toHaveBeenCalledTimes(1);
    });
});
