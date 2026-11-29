// App screenshots for the install window (task 24.2): Chrome on Android and desktop shows a richer install dialog when
// the manifest has screenshots - one "wide" (desktop) and one narrow (phone). Taken as a guest in English from a running
// site (the dev server with the API, or any deployed copy), with the Chromium from the frontend's Playwright; writes
// frontend/public/screenshots/*.png, whose sizes are listed in manifest.webmanifest (checked by
// services/__tests__/manifest.test.ts; e2e pwa.e2e.ts checks that nginx serves them).
//
//   (API on 127.0.0.1:8000 and `npm run dev` running)
//   cd frontend && node ../scripts/dev/build_pwa_screenshots.mjs [site address, default http://127.0.0.1:3000]
//
// The pages show only the site itself (pieces and boards with free licences, ATTRIBUTION.md), no player data: a guest
// sees the bots' hall and the puzzles without an account.

import {mkdirSync} from 'node:fs';
import {dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const OUT = join(ROOT, 'frontend', 'public', 'screenshots');
const require = createRequire(join(ROOT, 'frontend', 'package.json'));
const {chromium} = require('@playwright/test');

const BASE = process.argv[2] ?? 'http://127.0.0.1:3000';
// name, page, CSS viewport and pixel ratio (the image size is viewport x ratio, listed in the manifest), and what to
// press before the shot - on the phone a puzzle is opened, so the board is in the picture.
const SHOTS = [
    {name: 'wide-hall', path: '/', viewport: {width: 1280, height: 720}, scale: 1},
    {
        name: 'narrow-puzzles', path: '/puzzles', viewport: {width: 360, height: 640}, scale: 2,
        prepare: async (page) => {
            await page.getByRole('button', {name: 'Start'}).first().click();
            await page.waitForLoadState('networkidle');
        },
    },
];
// Headless Chromium draws scrollbars; a phone does not.
const NO_SCROLLBARS = 'html, body { scrollbar-width: none; } ::-webkit-scrollbar { display: none; }';
// Time for the board, the pieces and the fonts to settle after the network is quiet.
const SETTLE_MS = 1500;

mkdirSync(OUT, {recursive: true});
const browser = await chromium.launch();
try {
    for (const shot of SHOTS) {
        const context = await browser.newContext({viewport: shot.viewport, deviceScaleFactor: shot.scale, locale: 'en-GB'});
        await context.addInitScript(() => {
            localStorage.setItem('regence_language', 'en');
        });
        const page = await context.newPage();
        await page.goto(BASE + shot.path, {waitUntil: 'networkidle'});
        await page.addStyleTag({content: NO_SCROLLBARS});
        if (shot.prepare) await shot.prepare(page);
        await page.waitForTimeout(SETTLE_MS);
        const file = join(OUT, `${shot.name}.png`);
        await page.screenshot({path: file});
        console.log(`${file}: ${shot.viewport.width * shot.scale}x${shot.viewport.height * shot.scale}`);
        await context.close();
    }
} finally {
    await browser.close();
}
