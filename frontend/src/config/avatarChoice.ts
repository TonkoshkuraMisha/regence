// --- FILE: frontend/src/config/avatarChoice.ts ---
// The avatar picker's walk over the registry of config/avatars.ts (task 48.30): the sets of a kind, the pictures of a
// set in the picker's order, and the code of a chosen picture - the inverse of parseAvatar, which avatarChoice.test.ts
// holds for every picture of every set. Only the settings' picker (components/AvatarPicker.tsx) uses it, so it rides in
// that page's lazy chunk; the registry and the parsing that every avatar on every page needs stay in config/avatars.ts,
// in the first load (its budget: scripts/check-bundle-size.mjs). Pure functions, no network.

import {
    AVATAR_PIECES, type AvatarKind, type AvatarSet, PIECE_AVATAR_SETS, PORTRAIT_SETS, SHORT_CODE_SET, isPieceSet,
} from './avatars';

/** The kind of pictures a set holds. */
export function setKind(set: AvatarSet): AvatarKind {
    return isPieceSet(set) ? 'pieces' : 'people';
}

/** The items of a set in the picker's order: the twelve pieces, or the portrait numbers "01".."NN". */
export function setItems(set: AvatarSet): readonly string[] {
    if (isPieceSet(set)) return AVATAR_PIECES;
    return Array.from({length: PORTRAIT_SETS[set]}, (_, i) => String(i + 1).padStart(2, '0'));
}

/** The code of a picture: the short form for a Lewis piece (as task 18.4 stored it), the full form for the rest. */
export function avatarCodeOf(set: AvatarSet, item: string, background: number): string {
    return set === SHORT_CODE_SET ? `${item}-${background}` : `${set}.${item}-${background}`;
}

/** All sets of a kind, in the picker's order. */
export function setsOfKind(kind: AvatarKind): readonly AvatarSet[] {
    return kind === 'pieces' ? PIECE_AVATAR_SETS : (Object.keys(PORTRAIT_SETS) as (keyof typeof PORTRAIT_SETS)[]);
}
