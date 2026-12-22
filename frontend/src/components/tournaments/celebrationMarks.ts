// --- FILE: frontend/src/components/tournaments/celebrationMarks.ts ---
// "The celebration of this tournament has been shown" (TournamentCelebration.tsx): a mark in localStorage under
// regence_celebrated_<id>, where the id is the tournament number or a string like "arena-5" for arenas (33.5). A module of
// its own so that the tournament bar on the board asks it without loading the celebration window, which is a chunk of
// its own (task 48.10, components/ui/lazyWindow.tsx).

// localStorage key prefix: a mark "the celebration for this tournament has already been shown".
const STORAGE_PREFIX = 'regence_celebrated_';

/** The celebration has not yet been shown for this tournament (storage unavailable - we show it). */
export function shouldCelebrate(tournamentId: number | string): boolean {
    try {
        return localStorage.getItem(`${STORAGE_PREFIX}${tournamentId}`) === null;
    } catch {
        return true;
    }
}

/** Remembers that the celebration for the tournament has been shown. */
export function markCelebrated(tournamentId: number | string): void {
    try {
        localStorage.setItem(`${STORAGE_PREFIX}${tournamentId}`, '1');
    } catch {
        // Storage unavailable - the celebration will show once more, no harm done.
    }
}
