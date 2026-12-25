// --- FILE: frontend/src/components/puzzles/puzzleModes.ts ---
// Puzzle page modes and their groups (puzzle page design, owner's plan 18.11). The eight modes used to stand
// as identical buttons in one grid; now they are laid out by meaning:
//   solve  - "Solve": database puzzles by rating, the daily puzzle, a timed run;
//   train  - "Train": a path through techniques, generator exercises, defence, "Save the game";
//   review - "Your games": "My mistakes", positions from the player's own games.
// A new mode is a row in MODE_GROUPS, a colour glyph in MODE_GLYPHS (also used by the header menu) and its card's action in MODE_ACTIONS
// (a mode whose card shows a position the server sends is also in PREVIEWED_MODES); labels come from puzzles.modes.*, explanations from
// puzzles.modeInfo.*, group names from puzzles.modeGroups.* (all language catalogs).
// Pure data without network or state; used by PuzzlesPage.tsx and PuzzleModePicker.tsx.

import type {GlyphName} from '../ui/glyphs/glyphArt';

/** Puzzle page modes; the value goes into the puzzles.modes.* keys and into the buttons' data-testid. */
export type Mode = 'rated' | 'themes' | 'defense' | 'save' | 'drills' | 'personal' | 'daily' | 'timed';
/** Group of mode tabs (puzzles.modeGroups.* key). */
export type ModeGroupId = 'solve' | 'train' | 'review';

/** Mode groups in display order: the row order sets the order of tabs and cards. */
export const MODE_GROUPS: { id: ModeGroupId; modes: Mode[] }[] = [
    {id: 'solve', modes: ['rated', 'daily', 'timed']},
    {id: 'train', modes: ['themes', 'drills', 'defense', 'save']},
    {id: 'review', modes: ['personal']},
];

/**
 * Modes open to a guest (task 23.7): the server records nothing of a guest, so a timed run (records), exercises and
 * defence (records, progress) and "My mistakes" (the player's games) need sign-in.
 */
export const GUEST_MODES: ReadonlySet<Mode> = new Set<Mode>(['rated', 'daily', 'themes', 'save']);

/** The mode groups a viewer sees: all for a signed-in player, only GUEST_MODES for a guest. */
export function modeGroupsFor(signedIn: boolean): { id: ModeGroupId; modes: Mode[] }[] {
    return MODE_GROUPS.map((group) => ({...group, modes: group.modes.filter((m) => signedIn || GUEST_MODES.has(m))}))
        .filter((group) => group.modes.length > 0);
}

/** All modes in group order: checking a jump to the page with a ready mode (the daily warm-up). */
export const MODES: Mode[] = MODE_GROUPS.flatMap((group) => group.modes);

/**
 * Modes whose card shows a position the mode serves, sent by the server (/puzzles/previews, src/services/puzzle_previews.py;
 * task 48.31, step 8); the others - "By rating" and "Timed", where every choice of a puzzle starts an attempt - show their
 * glyph as the emblem.
 */
export const PREVIEWED_MODES: ReadonlySet<Mode> = new Set<Mode>(['daily', 'themes', 'save', 'drills', 'defense', 'personal']);

/**
 * What choosing a mode's card does, named by the card's action label: "start" serves a puzzle at once (PuzzlesPage
 * chooseMode loads it), "open" opens the mode's own panel or page first, where the player starts (task 48.31, step 8).
 */
export const MODE_ACTIONS: Record<Mode, 'start' | 'open'> = {
    rated: 'start',
    daily: 'start',
    save: 'start',
    personal: 'start',
    timed: 'open',
    themes: 'open',
    drills: 'open',
    defense: 'open',
};

/** Colour glyph of each mode (ui/glyphs) for tabs, cards and the header menu; an entry is required for every Mode. */
export const MODE_GLYPHS: Record<Mode, GlyphName> = {
    rated: 'gauge',
    daily: 'calendar',
    timed: 'stopwatch',
    themes: 'tags',
    drills: 'gear',
    defense: 'tower',
    save: 'lifebuoy',
    personal: 'personal',
};
