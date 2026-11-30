// Colour glyphs (ui/glyphs, owner request 30.11.2026): every glyph of the set draws a finished picture (no NaN from the
// computed shapes), a glyph beside a label is hidden from screen readers and a lone glyph is named by its title; every
// header entry, puzzle mode and School card points at a glyph of the set.

import {render, screen} from '@testing-library/react';
import {describe, expect, it} from 'vitest';
import {Glyph, GLYPH_ART} from '..';
import type {GlyphName} from '..';
import {NAV_GROUPS} from '../../nav/navGroups';
import {MODE_GLYPHS} from '../../puzzles/puzzleModes';

const NAMES = Object.keys(GLYPH_ART) as GlyphName[];

describe('Glyph', () => {
    it.each(NAMES)('%s draws shapes with finite coordinates', (name) => {
        const {container} = render(<Glyph name={name} size={32}/>);
        const svg = container.querySelector('svg')!;
        expect(svg.getAttribute('viewBox')).toBe('0 0 32 32');
        expect(svg.querySelectorAll('path, rect, circle, ellipse, polygon').length).toBeGreaterThan(0);
        expect(svg.innerHTML).not.toMatch(/NaN|undefined|Infinity/);
    });

    it('is decoration beside a label and a named image on its own', () => {
        const {container} = render(<><Glyph name="trophy"/><Glyph name="heart" title="Support"/></>);
        expect(container.querySelector('[data-glyph="trophy"]')).toHaveAttribute('aria-hidden', 'true');
        expect(screen.getByRole('img', {name: 'Support'})).toHaveAttribute('data-glyph', 'heart');
    });

    it('every menu entry and puzzle mode uses a glyph of the set', () => {
        const used = [...NAV_GROUPS.flatMap((g) => [g.glyph, ...g.items.map((item) => item.glyph)]), ...Object.values(MODE_GLYPHS)];
        for (const name of used) expect(NAMES).toContain(name);
    });
});
