// App icons (task 24.2, emblem since 30.11.2026): the PNG icons are rasterised from frontend/public/icons/icon.svg - the
// regence emblem (frontend/src/components/brand/Logo.tsx) on the header's dark wood, the source of truth for every icon.
// plain - the SVG as it is (rounded corners); maskable and Apple - the background to the edges and the emblem inside the
// "safe zone" (80 % in the centre): Android and iOS crop the icon themselves. Rasterised by the Chromium of the
// frontend's Playwright. Run after changing the emblem: node scripts/dev/build_pwa_icons.mjs
import {readFileSync} from 'node:fs';
import {dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const OUT = join(ROOT, 'frontend', 'public', 'icons');
const require = createRequire(join(ROOT, 'frontend', 'package.json'));
const {chromium} = require('@playwright/test');

const PLAIN = readFileSync(join(OUT, 'icon.svg'), 'utf8');
/** The emblem itself: the nested 48x48 svg of icon.svg. */
const EMBLEM = /<svg x="[^"]*" y="[^"]*" width="[^"]*" height="[^"]*" viewBox="0 0 48 48">[\s\S]*?<\/svg>/.exec(PLAIN)?.[0];
if (!EMBLEM) throw new Error('icon.svg has no nested 48x48 emblem');
/** The background colour of icon.svg (its first rect). */
const BG = /<rect[^>]*fill="(#[0-9A-Fa-f]{6})"/.exec(PLAIN)?.[1] ?? '#2A1A0E';
/** Emblem side in the maskable icon: inside the 80 % safe zone. */
const MASKABLE_EMBLEM = 320;

/** 512x512 icon: plain - icon.svg itself; maskable - background to the edges, a smaller emblem in the centre. */
function icon(kind) {
    if (kind === 'plain') return PLAIN.replace(/^<!--[\s\S]*?-->\s*/, '');
    const offset = (512 - MASKABLE_EMBLEM) / 2;
    const emblem = EMBLEM.replace(/<svg x="[^"]*" y="[^"]*" width="[^"]*" height="[^"]*"/,
        `<svg x="${offset}" y="${offset}" width="${MASKABLE_EMBLEM}" height="${MASKABLE_EMBLEM}"`);
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">
  <rect width="512" height="512" fill="${BG}"/>
  ${emblem}
</svg>
`;
}

const TARGETS = [
    {file: 'icon-192.png', kind: 'plain', size: 192},
    {file: 'icon-512.png', kind: 'plain', size: 512},
    {file: 'icon-maskable-512.png', kind: 'maskable', size: 512},
    // iOS rounds the corners itself and dislikes transparency - background to the edges, as with maskable.
    {file: 'apple-touch-icon.png', kind: 'maskable', size: 180},
];


const browser = await chromium.launch();
try {
    for (const target of TARGETS) {
        const page = await browser.newPage({viewport: {width: target.size, height: target.size}});
        const svg = icon(target.kind).replace('viewBox="0 0 512 512"', `viewBox="0 0 512 512" width="${target.size}" height="${target.size}"`);
        await page.setContent(`<html><body style="margin:0;background:transparent">${svg}</body></html>`);
        await page.screenshot({path: join(OUT, target.file), omitBackground: true, clip: {x: 0, y: 0, width: target.size, height: target.size}});
        await page.close();
        console.log('icons/' + target.file);
    }
} finally {
    await browser.close();
}
