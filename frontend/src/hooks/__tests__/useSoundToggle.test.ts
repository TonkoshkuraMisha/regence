// --- FILE: frontend/src/hooks/__tests__/useSoundToggle.test.ts ---
// The sound switch (task 48.13, step 16): it starts from soundEngine's saved setting, turning sound off is silent,
// turning it back on plays a short move sound.

import {act, renderHook} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {soundEngine} from '../../services/soundEngine';
import {useSoundToggle} from '../useSoundToggle';

describe('useSoundToggle', () => {
    afterEach(() => {
        vi.restoreAllMocks();
        soundEngine.setMuted(false);
    });

    it('starts from the saved setting', () => {
        soundEngine.setMuted(true);
        expect(renderHook(() => useSoundToggle()).result.current.muted).toBe(true);
    });

    it('off is silent, back on plays a move sound', () => {
        soundEngine.setMuted(false);
        const play = vi.spyOn(soundEngine, 'play').mockImplementation(() => undefined);
        const {result} = renderHook(() => useSoundToggle());
        act(() => result.current.toggle());
        expect(result.current.muted).toBe(true);
        expect(soundEngine.isMuted()).toBe(true);
        expect(play).not.toHaveBeenCalled();
        act(() => result.current.toggle());
        expect(result.current.muted).toBe(false);
        expect(play).toHaveBeenCalledExactlyOnceWith('move');
    });
});
