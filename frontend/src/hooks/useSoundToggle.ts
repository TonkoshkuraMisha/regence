// --- FILE: frontend/src/hooks/useSoundToggle.ts ---
// The site's sound switch (task 48.13, step 16): whether sound is off, and turning it on or off. The setting itself is
// soundEngine's (services/soundEngine.ts, kept in localStorage); turning sound back on plays a short move sound, so the
// player hears that it works. The play board, the game viewer and the settings page each had a copy of this.

import {useCallback, useState} from 'react';
import {soundEngine} from '../services/soundEngine';

export interface SoundToggle {
    /** Sound is off. */
    muted: boolean;
    /** Turns sound off, or on with a short move sound. */
    toggle: () => void;
}

export function useSoundToggle(): SoundToggle {
    const [muted, setMuted] = useState<boolean>(() => soundEngine.isMuted());
    const toggle = useCallback(() => {
        const next = soundEngine.toggleMute();
        setMuted(next);
        if (!next) soundEngine.play('move');
    }, []);
    return {muted, toggle};
}
