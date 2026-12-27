// The first-load budget (task 36.6, engineering standard section 8: "first load on a mid-range phone over 4G under ~3 s;
// bundle size tracked in CI"). After `npm run build`, sums the gzip size of what the home page loads before it can run:
// the entry script of dist/index.html, the chunks it preloads, and its stylesheets. Fails when the sum is over
// FIRST_LOAD_BUDGET_KB, so a heavy library imported into the first bundle is caught in the pull request, not by players.
// Pages, the board, charts, lessons and Sentry are separate chunks (App.tsx lazy routes) and do not count: the sum is what
// every page loads first; the home page adds the board's chunks to it (about 118 KB, fetched alongside the sign-in restore).
// Run: npm run size   (CI: the frontend job, after the build)

import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {gzipSync} from 'node:zlib';

/**
 * The gzip budget of the first load, KB - a ratchet: it only goes down. Measured 02.12.2026 at 326 KB (only English in it
 * since task 36.13); 12.12.2026 at 359 KB after the windows went lazy and the libraries got files of their own (task
 * 48.10), so the budget came down from 400 to 375 KB; 16.12.2026 at 365 KB after date-fns left the client (its patterns
 * are formatted by i18n/format.ts), so 370 KB; 20.12.2026 at 363 KB after the arena pages left the board's first load
 * (task 48.28), so 366 KB; 22.12.2026 at 361.7 KB, with the skins and avatars of release 0.19.29, after the tournament
 * celebration became a chunk of its own (TournamentGameBar fetches it as soon as it shows), so 364 KB; 25.12.2026 at
 * 354.7 KB on the tree of train 187 (363.9 KB before) after the "Club coach" cards of the game result became a chunk of
 * their own (GameSummaryPanel.tsx, fetched as a game starts), so 357 KB; 26.12.2026 the game actions kept until answered
 * (task 39.188) took it to 357.6 KB, and the board's X-ray layer became a chunk of its own (xray/lazyXrayOverlay.ts,
 * fetched as soon as a mode is on): 353.2 KB without 39.188, about 354 KB with it, so 356 KB; 27.12.2026 at
 * 280.2 KB on the tree of train 223 (355.1 KB before) after the board (Chessboard, with chess.js) became a chunk
 * of its own (task 48.10), so 283 KB.
 */
const FIRST_LOAD_BUDGET_KB = 283;

const DIST = join(import.meta.dirname, '..', 'dist');
const html = readFileSync(join(DIST, 'index.html'), 'utf8');
const files = [
    ...html.matchAll(/<script[^>]+src="\/([^"]+\.js)"/g),
    ...html.matchAll(/<link[^>]+rel="modulepreload"[^>]+href="\/([^"]+\.js)"/g),
    ...html.matchAll(/<link[^>]+rel="stylesheet"[^>]+href="\/([^"]+\.css)"/g),
].map((match) => match[1]);
if (files.length === 0) {
    console.error('check-bundle-size: no entry script in dist/index.html - run npm run build first');
    process.exit(1);
}
let total = 0;
for (const file of [...new Set(files)]) {
    const gz = gzipSync(readFileSync(join(DIST, file))).length / 1024;
    total += gz;
    console.log(`${gz.toFixed(1).padStart(8)} KB  ${file}`);
}
console.log(`${total.toFixed(1).padStart(8)} KB  first load (budget ${FIRST_LOAD_BUDGET_KB} KB)`);
if (total > FIRST_LOAD_BUDGET_KB) {
    console.error(`First load is over budget by ${(total - FIRST_LOAD_BUDGET_KB).toFixed(1)} KB: move the new import into a lazy chunk.`);
    process.exit(1);
}
