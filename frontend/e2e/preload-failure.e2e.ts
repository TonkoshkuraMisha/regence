/// <reference lib="dom" />
// A chunk fetched ahead of need that fails to download leaves the page as it is (task 39.176). The sign-in window's
// chunk is fetched while a guest's browser is idle; a listener on Vite's preload error used to reload the guest's page
// in the middle of whatever they did when that fetch failed, although the preload handled its failure. Here the first
// request for the chunk fails, as on a poor network: the page must keep its state, and opening the window must ask for
// the chunk again and open it (Chrome does not keep a failed import of a module). The PWA's service worker is blocked:
// it would serve the chunk from its cache, past page.route.

import {expect, test} from '@playwright/test';

test.use({serviceWorkers: 'block'});

/** The sign-in window's chunk as the built client names it (Vite: the module's name and a hash). */
const AUTH_CHUNK = /\/assets\/AuthModal-[^/]+\.js$/;

test('a failed preload of the sign-in window leaves a guest\'s page as it is, and the window still opens', async ({page}) => {
    let requests = 0;
    await page.route(AUTH_CHUNK, (route) => {
        requests += 1;
        return requests === 1 ? route.abort('failed') : route.continue();
    });
    let loads = 0;
    page.on('load', () => {
        loads += 1;
    });
    await page.goto('/');
    await page.evaluate(() => {
        (window as Window & { e2eMarker?: string }).e2eMarker = 'kept';
    });
    await expect.poll(() => requests, {timeout: 20_000}).toBe(1);   // the idle preload asked, and its request failed
    await page.waitForTimeout(2_000);                                // a reload would have started by now
    expect(loads).toBe(1);
    expect(await page.evaluate(() => (window as Window & { e2eMarker?: string }).e2eMarker)).toBe('kept');

    await page.getByRole('banner').getByRole('button', {name: 'Log in'}).click();
    await expect(page.getByRole('dialog', {name: 'Log in to regence'})).toBeVisible();
    await expect(page.locator('#auth-password')).toBeVisible();      // the sign-in form, not the window's error
    await expect(page.getByTestId('window-error')).toHaveCount(0);
    expect(requests).toBe(2);
    expect(loads).toBe(1);
});
