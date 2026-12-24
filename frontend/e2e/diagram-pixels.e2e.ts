// Position diagrams at the owner's screen scale (24.12.2026, "some squares of the boards are deformed"): in a laptop
// window at Windows' 125 % (1536 x 730 CSS px, 1.25 device pixels per CSS px) every square of every diagram on the two
// catalogue pages spans the same whole number of device pixels. jsdom lays nothing out, and the layout suite runs at
// scale 1, where a size whole in CSS px passes even when it is a fraction of a device pixel at 125 % - so this spec opens
// the pages at that scale. It checks the layout (each square's box times devicePixelRatio), which Playwright's emulated
// scale keeps exact; the emulation resamples only the painted picture, so the painted sizes of PR #1587 were measured in
// Chrome started at a real scale. A guest sees both pages; the diagrams come from the client's own content.

import {expect, test} from '@playwright/test';

/** Off a whole number of device pixels by more than this, a square is painted unlike its neighbours. Layout positions
 * are kept in 1/64 px (0.02 device px at 1.25); the 13.75 px square that Chrome painted 17 and 18 px is 0.19 off. */
const TOLERANCE_PX = 0.05;

test.use({viewport: {width: 1536, height: 730}, deviceScaleFactor: 1.25});

for (const route of ['/train/mating', '/learn/endgames']) {
    test(`diagram squares fall on whole device pixels at 125 %: ${route}`, async ({page}) => {
        await page.goto(route);
        await page.waitForLoadState('networkidle');
        await expect(page.getByTestId('mini-diagram').first()).toBeVisible();
        const problems = await page.$$eval('[data-testid="mini-diagram"]', (diagrams, tolerance) => diagrams.flatMap((diagram, i) => {
            const sizes = Array.from(diagram.children).flatMap((square) => {
                const rect = square.getBoundingClientRect();
                return [rect.width * window.devicePixelRatio, rect.height * window.devicePixelRatio];
            });
            const uneven = sizes.some((size) => Math.abs(size - Math.round(size)) > tolerance || Math.abs(size - sizes[0]) > tolerance);
            return uneven ? [`diagram ${i}: squares ${sizes.slice(0, 4).map((size) => size.toFixed(2)).join(', ')} device px`] : [];
        }), TOLERANCE_PX);
        expect(problems).toEqual([]);
    });
}
