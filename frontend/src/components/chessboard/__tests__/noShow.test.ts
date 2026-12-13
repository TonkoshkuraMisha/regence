// --- FILE: frontend/src/components/chessboard/__tests__/noShow.test.ts ---
// The words of an arena first-move no-show (task 46.5, owner's decision of 12.12.2026): a win or a loss by no-show for the
// players, the side named for a spectator, and nothing outside an arena (no no_show) - then the abort text stays.

import {describe, expect, it} from 'vitest';
import {translate} from '../../../i18n';
import {describeGameOver, describeNoShow} from '../status';
import {renderUiMessage} from '../../../i18n';

const en = (message: Parameters<typeof renderUiMessage>[0]) => renderUiMessage(message, (key, params) => translate('en', key, params));

describe('describeNoShow', () => {
    it('the players read a win or a loss by no-show', () => {
        expect(en(describeNoShow('white', 'black')!)).toBe('Your opponent did not make the first move: a win by no-show in the arena.');
        expect(en(describeNoShow('white', 'white')!)).toBe('You did not make the first move: a loss by no-show in the arena.');
    });

    it('a spectator reads which side did not move', () => {
        expect(en(describeNoShow('black', null)!)).toBe('Black did not make the first move: a win by no-show for the other side in the arena.');
    });

    it('outside an arena there is no no-show, and the abort text stays', () => {
        expect(describeNoShow(undefined, 'white')).toBeNull();
        expect(describeNoShow(null, null)).toBeNull();
        expect(en(describeGameOver('*', 'aborted')!)).toBe('The game was aborted on move 1 (rating unchanged).');
    });
});
