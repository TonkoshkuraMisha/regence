// Boards and position diagrams on whole device pixels (owner, 24.12.2026: "some squares of the boards are deformed";
// 25.12.2026: "some ranks are stretched and some squeezed, on large screens too"). At the screen scales players use -
// a laptop at Windows' 125 % and 150 %, a full HD screen at 100 %, a large screen at 175 % - every square of every board
// and diagram on the pages a guest opens spans the same whole number of device pixels. jsdom lays nothing out, and the
// layout suite runs at scale 1 only, so this spec opens the pages at those scales. It checks the layout (each square's box
// times devicePixelRatio), which Playwright's emulated scale keeps exact to its 1/64 px. The emulation resamples the
// painted picture, so the painted sizes are measured in Chrome started at a real scale (frontend/scripts/ui-stand.mjs),
// and it raises a border under one CSS px to one CSS px: a frame drawn inside a board's width took that from the squares
// (CI of train 188), so every frame is drawn outside them (ui/boardGeometry.ts, framedSquaresStyle).
// The boards come from the client's own content: the game board of the home page, a lesson's board, the catalogues.

import {expect, test} from '@playwright/test';
import type {Page} from '@playwright/test';

/** Off a whole number of device pixels by more than this, a square is painted unlike its neighbours. The emulated
 * layout keeps 1/64 CSS px (0.03 device px at 175 %); the 64.75 px squares Chrome painted 64 and 65 px are 0.25 off. */
const TOLERANCE_PX = 0.05;

/** Screens players use: the owner's laptop, a full HD monitor, a laptop at 150 % and a large monitor at 175 %. */
const SCREENS = [
    {name: 'laptop at 125 %', viewport: {width: 1536, height: 730}, deviceScaleFactor: 1.25},
    {name: 'full HD at 100 %', viewport: {width: 1920, height: 1080}, deviceScaleFactor: 1},
    {name: 'laptop at 150 %', viewport: {width: 1280, height: 640}, deviceScaleFactor: 1.5},
    {name: 'large screen at 175 %', viewport: {width: 1463, height: 800}, deviceScaleFactor: 1.75},
] as const;

/** Pages a guest opens and the board each must show: the catalogues' diagrams, the game board, a lesson's board. */
const PAGES = [
    {route: '/train/mating', board: '[data-testid="mini-diagram"]'},
    {route: '/learn/endgames', board: '[data-testid="mini-diagram"]'},
    {route: '/', board: '[data-square="a1"]'},
    {route: '/learn/tactics-pin', board: '[data-testid="puzzle-board"]'},
] as const;

/** Every 8 by 8 grid on the page whose squares are not all the same whole number of device pixels. */
async function unevenGrids(page: Page): Promise<string[]> {
    return page.$$eval('.grid-cols-8.grid-rows-8', (grids, tolerance) => grids.flatMap((grid, i) => {
        if (grid.getBoundingClientRect().width === 0) return [];
        // The squares are the grid's items: an overlay over them is positioned absolutely and takes no cell.
        const squares = Array.from(grid.children).filter((child) => {
            const style = getComputedStyle(child);
            return style.display !== 'none' && !['absolute', 'fixed'].includes(style.position);
        });
        if (squares.length !== 64) return [`grid ${i}: ${squares.length} squares`];
        const sizes = squares.flatMap((square) => {
            const rect = square.getBoundingClientRect();
            return [rect.width * window.devicePixelRatio, rect.height * window.devicePixelRatio];
        });
        const uneven = sizes.some((size) => Math.abs(size - Math.round(size)) > tolerance || Math.abs(size - sizes[0]) > tolerance);
        return uneven ? [`grid ${i}: squares ${sizes.slice(0, 4).map((size) => size.toFixed(2)).join(', ')} device px`] : [];
    }), TOLERANCE_PX);
}

for (const screen of SCREENS) {
    test.describe(screen.name, () => {
        test.use({viewport: screen.viewport, deviceScaleFactor: screen.deviceScaleFactor});

        for (const {route, board} of PAGES) {
            test(`board squares fall on whole device pixels: ${route}`, async ({page}) => {
                await page.goto(route);
                await page.waitForLoadState('networkidle');
                await expect(page.locator(board).first()).toBeVisible();
                expect(await unevenGrids(page)).toEqual([]);
            });
        }
    });
}
