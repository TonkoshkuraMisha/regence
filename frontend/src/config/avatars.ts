// --- FILE: frontend/src/config/avatars.ts ---
// The avatar registry (task 18.4; task 48.30 on the owner's request of 22.12.2026: avatars closer to chess and to people,
// from free sets on our own server). An avatar is a picture of a bundled set on one of the avatar background colours:
// - a piece of one of the site's free piece sets (public/assets/pieces/<set>/<piece>.svg, licences in ATTRIBUTION.md);
// - an illustrated portrait (public/assets/avatars/<set>/<NN>.svg, drawn once from free avatar styles by
//   scripts/build-avatars.mjs).
// The code the profile stores is "<set>.<item>-<background>" ("fantasy.wN-3", "lorelei.07-2"); the short "wN-3" of task
// 18.4 is a Lewis piece and stays valid. The server keeps the same registry (src/services/avatars.py) and refuses any
// other code; tests/test_avatars.py checks that the two lists and the files agree. Pure data and parsing, no network.

/** The kinds of pictures, in the picker's order: the categories of its tabs. */
export const AVATAR_KINDS = ['pieces', 'people'] as const;
export type AvatarKind = typeof AVATAR_KINDS[number];

/** Pieces available as an avatar: the colour and kind code of the piece (the SVG file name without the extension). */
export const AVATAR_PIECES = ['wK', 'wQ', 'wR', 'wB', 'wN', 'wP', 'bK', 'bQ', 'bR', 'bB', 'bN', 'bP'] as const;

/** Piece sets offered as avatars (every illustrated set of the site; the flat "shapes" is not); the first is the short code's. */
export const PIECE_AVATAR_SETS = ['lewis', 'fantasy', 'celtic', 'spatial', 'chessnut', 'rhosgfx', 'papercut', 'totoy', 'firi'] as const;

/** Portrait sets -> how many portraits each has (PER_SET of scripts/build-avatars.mjs). */
export const PORTRAIT_SETS = {lorelei: 24, notionists: 24, peeps: 24, adventurer: 24, micah: 24} as const;

/** Avatar background colours; the avatar code stores an index into this list. */
export const AVATAR_BACKGROUNDS = ['#D0A972', '#7FA37A', '#7A9CC6', '#C98A7A', '#A58BC4', '#D6C26E', '#6FB0AA', '#B9B2A6'] as const;

/** The set of the short code of task 18.4. */
const SHORT_CODE_SET = PIECE_AVATAR_SETS[0];

export type AvatarSet = typeof PIECE_AVATAR_SETS[number] | keyof typeof PORTRAIT_SETS;

/** A parsed avatar: which set, which picture of it, which background, and the file to show. */
export interface AvatarPicture {
    kind: AvatarKind;
    set: AvatarSet;
    /** A piece code ("wN") or a portrait number ("07"). */
    item: string;
    background: number;
    src: string;
}

const SHORT_RE = /^([wb][KQRBNP])-(\d)$/;
const FULL_RE = /^([a-z]+)\.([wb][KQRBNP]|\d{2})-(\d)$/;

/** Whether a set holds pieces (otherwise portraits). */
export const isPieceSet = (set: string): set is typeof PIECE_AVATAR_SETS[number] =>
    (PIECE_AVATAR_SETS as readonly string[]).includes(set);
const isPortraitSet = (set: string): set is keyof typeof PORTRAIT_SETS => Object.hasOwn(PORTRAIT_SETS, set);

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

/** Reads a code; null for anything that is not a picture of a registered set on a registered background. */
export function parseAvatar(code: string | null | undefined): AvatarPicture | null {
    if (!code) return null;
    const short = SHORT_RE.exec(code);
    const full = short ? null : FULL_RE.exec(code);
    const [set, item, background] = short ? [SHORT_CODE_SET, short[1], short[2]] : full ? [full[1], full[2], full[3]] : [];
    if (set === undefined || item === undefined || background === undefined) return null;
    const index = Number(background);
    if (index >= AVATAR_BACKGROUNDS.length) return null;
    if (isPieceSet(set)) {
        if (!(AVATAR_PIECES as readonly string[]).includes(item)) return null;
        return {kind: 'pieces', set, item, background: index, src: `/assets/pieces/${set}/${item}.svg`};
    }
    if (isPortraitSet(set) && /^\d{2}$/.test(item) && Number(item) >= 1 && Number(item) <= PORTRAIT_SETS[set]) {
        return {kind: 'people', set, item, background: index, src: `/assets/avatars/${set}/${item}.svg`};
    }
    return null;
}

/** All sets of a kind, in the picker's order. */
export function setsOfKind(kind: AvatarKind): readonly AvatarSet[] {
    return kind === 'pieces' ? PIECE_AVATAR_SETS : (Object.keys(PORTRAIT_SETS) as (keyof typeof PORTRAIT_SETS)[]);
}
