// The regence emblem (a knight in a laurel wreath) is one generated file, frontend/public/brand/emblem.svg: the header
// logo shows it, the favicon is the same file and the app icon nests it. The test keeps the copies equal and checks the
// symmetry the owner asked for (01.12.2026): the left branch is the mirror of the right one around x = 24, and the
// knight's plinth stands on that axis.

import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {describe, expect, it} from 'vitest';
import {EMBLEM_SRC} from '../Logo';

const PUBLIC = join(__dirname, '..', '..', '..', '..', 'public');
const read = (file: string) => readFileSync(join(PUBLIC, file), 'utf8').replace(/\r\n/g, '\n');
const EMBLEM = read(EMBLEM_SRC.slice(1));
/** The emblem's vertical axis on its 48x48 grid. */
const AXIS_X = 24;
/** The knight's plinth centre on its own 100 x 100 grid (scripts/dev/build_emblem.mjs KNIGHT.plinthCentreX). */
const PLINTH_CENTRE_X = 50;

describe('the regence emblem', () => {
    it('the favicon is the emblem itself', () => {
        expect(read('favicon.svg')).toBe(EMBLEM);
    });

    it('the app icon nests the emblem drawing', () => {
        const body = EMBLEM.slice(EMBLEM.indexOf('<defs>'), EMBLEM.lastIndexOf('</svg>'));
        expect(read('icons/icon.svg')).toContain(body.trim());
    });

    it('the left branch is the right one mirrored around the axis', () => {
        expect(EMBLEM).toContain(`<use href="#branch" transform="matrix(-1 0 0 1 ${2 * AXIS_X} 0)"/>`);
    });

    it('the knight stands on the axis', () => {
        const match = /<g transform="translate\(([\d.]+) [\d.]+\) scale\(([\d.]+)\)"/.exec(EMBLEM);
        expect(match).not.toBeNull();
        const [, shift, scale] = match!;
        expect(Number(shift) + PLINTH_CENTRE_X * Number(scale)).toBeCloseTo(AXIS_X, 2);
    });
});
