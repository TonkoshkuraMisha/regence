/// <reference lib="dom" />
// Windows show everything at once (owner's remark of 02.12.2026): on a laptop screen the "New game" window - the time step
// and the bot catalog - and the registration window are wholly inside the browser window, and nothing in them scrolls.
// The time control used to be a drop-down list that overflowed the window and gave it a scroll bar; the bot catalog was
// two columns tall. Sizes: the owner's laptop at 125% (1536 x 730) and a short 1280 x 600 window.

import {expect, test} from '@playwright/test';
import type {Locator, Page} from '@playwright/test';
import {loginNewPlayer} from './helpers.ts';
import {languageState} from './languageState.ts';

const SIZES = [{width: 1536, height: 730}, {width: 1280, height: 600}];

/** Whether the dialog is inside the window and neither it nor anything in it has to scroll. */
async function expectFits(page: Page, dialog: Locator): Promise<void> {
    await expect(dialog).toBeVisible();
    const box = await dialog.boundingBox();
    const viewport = page.viewportSize();
    expect(box && viewport).toBeTruthy();
    expect(box!.y).toBeGreaterThanOrEqual(0);
    expect(box!.y + box!.height).toBeLessThanOrEqual(viewport!.height);
    const scrolling = await dialog.evaluate((root) => [root, ...Array.from(root.querySelectorAll('*'))]
        .filter((node) => node.scrollHeight > node.clientHeight + 1 && getComputedStyle(node).overflowY !== 'visible')
        .map((node) => node.getAttribute('data-testid') ?? node.tagName));
    expect(scrolling).toEqual([]);
}

for (const size of SIZES) {
    test.describe(`windows fit ${size.width}x${size.height}`, () => {
        test.use({viewport: size, storageState: languageState('uk')});

        test('New game: the time step and the bot catalog need no scroll', async ({page, request}) => {
            await loginNewPlayer(page, request, 'e2e_fit');
            await page.goto('/');
            await page.getByTestId('new-game-open').click();
            await page.getByTestId('new-game-step-who').click();
            await page.getByTestId('new-game-who-bot').click();
            const dialog = page.getByTestId('new-game');
            await expect(page.getByTestId('time-control-grid')).toBeVisible();
            await expectFits(page, dialog);
            await page.getByTestId('new-game-next').click();
            await expect(page.getByTestId('historical-bots-grid')).toBeVisible();
            await expectFits(page, dialog);
        });

        test('the registration window needs no scroll', async ({page}) => {
            await page.goto('/');
            await page.getByRole('button', {name: 'Увійти'}).first().click();
            await page.getByRole('button', {name: /Зареєструйтеся/}).click();
            await expectFits(page, page.getByRole('dialog'));
        });
    });
}
