// The "New game" window's choices for a bot game (useBotGameChoice.ts, task 48.13 step 106): a standard game with a
// random setup, from the start position and without a handicap until the player picks otherwise; each choice keeps its
// own value when another one changes.

import {act, renderHook} from '@testing-library/react';
import {describe, expect, it} from 'vitest';
import {NO_BOT_ODDS, useBotGameChoice} from '../useBotGameChoice';

describe('useBotGameChoice', () => {
    it('starts with a standard game, a random setup, the start position and no handicap', () => {
        const {result} = renderHook(() => useBotGameChoice());
        expect(result.current.botVariant).toBe('standard');
        expect(result.current.botSetupNumber).toBe('');
        expect(result.current.startFromPosition).toBe(false);
        expect(result.current.oddsChoice).toEqual(NO_BOT_ODDS);
        expect(NO_BOT_ODDS).toEqual({kind: 'none', giver: 'opponent'});
    });

    it('keeps each choice apart', () => {
        const {result} = renderHook(() => useBotGameChoice());
        act(() => result.current.setBotVariant('chess960'));
        act(() => result.current.setBotSetupNumber('518'));
        act(() => result.current.setOddsChoice({kind: 'knight', giver: 'me'}));
        expect(result.current.startFromPosition).toBe(false);
        act(() => result.current.setStartFromPosition(true));
        expect(result.current).toMatchObject({
            botVariant: 'chess960', botSetupNumber: '518', startFromPosition: true,
            oddsChoice: {kind: 'knight', giver: 'me'},
        });
    });
});
