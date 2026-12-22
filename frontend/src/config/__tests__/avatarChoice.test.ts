// The avatar picker's walk over the registry (task 48.30, config/avatarChoice.ts): every picture the picker offers has
// a code that parseAvatar reads back as that very picture on every background, every registered set sits under exactly
// one kind with all its pictures, and a Lewis piece keeps the short code of task 18.4.

import {describe, expect, it} from 'vitest';
import {AVATAR_BACKGROUNDS, AVATAR_KINDS, PIECE_AVATAR_SETS, PORTRAIT_SETS, parseAvatar} from '../avatars';
import {avatarCodeOf, setItems, setKind, setsOfKind} from '../avatarChoice';

describe('avatar choice', () => {
    it('reads the code of every offered picture back as that picture, on every background', () => {
        let pictures = 0;
        for (const kind of AVATAR_KINDS) {
            for (const set of setsOfKind(kind)) {
                expect(setKind(set)).toBe(kind);
                for (const item of setItems(set)) {
                    AVATAR_BACKGROUNDS.forEach((_, background) => {
                        const code = avatarCodeOf(set, item, background);
                        expect(parseAvatar(code), code).toMatchObject({kind, set, item, background});
                        pictures += 1;
                    });
                }
            }
        }
        const portraits = Object.values(PORTRAIT_SETS).reduce((sum, n) => sum + n, 0);
        const perBackground = PIECE_AVATAR_SETS.length * 12 + portraits;
        expect(pictures).toBe(perBackground * AVATAR_BACKGROUNDS.length);
    });

    it('lists every registered set under exactly one kind', () => {
        const listed = AVATAR_KINDS.flatMap((kind) => [...setsOfKind(kind)]);
        expect([...listed].sort()).toEqual([...PIECE_AVATAR_SETS, ...Object.keys(PORTRAIT_SETS)].sort());
        for (const [set, count] of Object.entries(PORTRAIT_SETS)) {
            expect(setItems(set as keyof typeof PORTRAIT_SETS)).toHaveLength(count);
        }
    });

    it('keeps the short code of task 18.4 for a Lewis piece and the full code for the rest', () => {
        expect(avatarCodeOf('lewis', 'wN', 3)).toBe('wN-3');
        expect(avatarCodeOf('fantasy', 'wN', 3)).toBe('fantasy.wN-3');
        expect(avatarCodeOf('lorelei', '07', 2)).toBe('lorelei.07-2');
    });
});
