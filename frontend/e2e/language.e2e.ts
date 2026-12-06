// UI language in a real browser: the first visit follows the browser - Ukrainian for a browser set to Ukrainian,
// English for any other language (owner decisions 22.11 and 06.12.2026, task 41.23); it switches in the header without
// a reload and the choice is remembered - after a reload the page stays in the chosen language.

import {expect, test} from '@playwright/test';

test.describe('UI language', () => {
    test('a Ukrainian browser gets Ukrainian; the choice of English survives a reload', async ({browser}) => {
        const context = await browser.newContext({locale: 'uk-UA', storageState: {cookies: [], origins: []}});
        const page = await context.newPage();
        await page.goto('/');

        await expect(page.locator('html')).toHaveAttribute('lang', 'uk');
        await expect(page.getByRole('banner').getByRole('button', {name: 'Гра', exact: true})).toBeVisible();
        await expect(page.getByRole('banner').getByRole('button', {name: 'Увійти'})).toBeVisible();

        await page.getByRole('combobox', {name: 'Мова'}).selectOption('en');
        await expect(page.locator('html')).toHaveAttribute('lang', 'en');
        await expect(page.getByRole('banner').getByRole('button', {name: 'Play', exact: true})).toBeVisible();
        await expect(page.getByRole('banner').getByRole('button', {name: 'Log in'})).toBeVisible();

        await page.reload();
        await expect(page.getByRole('banner').getByRole('button', {name: 'Play', exact: true})).toBeVisible();
        await context.close();
    });

    test('a browser with an unsupported language gets English', async ({browser}) => {
        const context = await browser.newContext({locale: 'de-DE', storageState: {cookies: [], origins: []}});
        const page = await context.newPage();
        await page.goto('/');

        await expect(page.locator('html')).toHaveAttribute('lang', 'en');
        await page.getByRole('banner').getByRole('button', {name: 'Log in'}).click();
        await expect(page.getByRole('dialog', {name: 'Log in to regence'})).toBeVisible();
        await context.close();
    });
});
