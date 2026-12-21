// The note of the bot the player faces (task 48.13, step 55): its motto until it remarks something, then the remark;
// "thinking..." only while it looks for a move.

import {render, screen} from '@testing-library/react';
import {describe, expect, it} from 'vitest';
import {BotOpponentNote} from '../BotOpponentNote';
import {renderStatus, status} from '../status';
import {t} from '../../../i18n';

describe('BotOpponentNote', () => {
    it('shows the motto before a remark, and no "thinking" while the bot waits', () => {
        render(<BotOpponentNote shortName="Ada" motto="Steady wins" thinking={false} comment={null}/>);
        const note = screen.getByTestId('opponent-note');
        expect(note.textContent).toContain(t('bots.thought', {name: 'Ada'}));
        expect(note.textContent).toContain('Steady wins');
        expect(note.textContent).not.toContain(t('bots.thinking'));
    });

    it('shows the remark instead of the motto, and "thinking" while the bot looks for a move', () => {
        const remark = status('status.botAborted');
        render(<BotOpponentNote shortName="Ada" motto="Steady wins" thinking comment={remark}/>);
        const note = screen.getByTestId('opponent-note');
        expect(note.textContent).toContain(renderStatus(remark, t));
        expect(note.textContent).not.toContain('Steady wins');
        expect(note.textContent).toContain(t('bots.thinking'));
    });
});
