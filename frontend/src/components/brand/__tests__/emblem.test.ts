// The regence emblem is drawn in three places - the header logo (Logo.tsx), the favicon and the app icon - and must be
// the same picture: the knight stands on the medallion's vertical axis (owner remark 01.12.2026: it sat right of centre)
// and the two SVG copies carry exactly the logo's knight transform.

import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {describe, expect, it} from 'vitest';
import {EMBLEM_AXIS_X, KNIGHT_SCALE, KNIGHT_TRANSFORM} from '../Logo';

const PUBLIC = join(__dirname, '..', '..', '..', '..', 'public');
/** The knight's plinth in its own coordinates (x, width) - see Logo.tsx. */
const PLINTH = {x: 8, width: 16.5};

describe('the regence emblem', () => {
    it('the knight and its plinth stand on the medallion axis, like the crown', () => {
        const shiftX = Number(/translate\(([\d.]+) /.exec(KNIGHT_TRANSFORM)?.[1]);
        const plinthCentre = shiftX + (PLINTH.x + PLINTH.width / 2) * KNIGHT_SCALE;
        expect(plinthCentre).toBeCloseTo(EMBLEM_AXIS_X, 2);
    });

    it.each(['favicon.svg', 'icons/icon.svg'])('%s carries the same knight transform as the logo', (file) => {
        const svg = readFileSync(join(PUBLIC, file), 'utf8');
        expect(svg).toContain(`transform="${KNIGHT_TRANSFORM}"`);
    });
});
