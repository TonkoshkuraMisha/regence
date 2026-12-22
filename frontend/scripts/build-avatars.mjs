// --- FILE: frontend/scripts/build-avatars.mjs ---
// Builds the illustrated "people" avatars (task 48.30, owner request 22.12.2026: avatars closer to chess and to people,
// from free sets on our own server). Each set is an avatar style of DiceBear (@dicebear/core and @dicebear/styles, dev
// dependencies only): this script draws a fixed number of portraits per style from fixed seeds and writes them as plain
// SVG files to public/assets/avatars/<set>/<NN>.svg, so the site serves them itself and no player's name ever reaches
// an outside service. The files are committed; the site needs neither DiceBear nor this script at run time.
//
// Which styles, and why (licences checked against node_modules/@dicebear/styles/LICENSE.md; ATTRIBUTION.md lists them):
// Lorelei (Lisa Wischofsky, CC0 1.0), Notionists (Zoish, CC0 1.0), Open Peeps (Pablo Stanley, CC0 1.0), Adventurer
// (Lisa Wischofsky, CC BY 4.0) and Micah (Micah Lanier, CC BY 4.0). Each set limits its parts to friendly ones (no
// masks, fangs, sad or angry faces), because a player wears the avatar in every game and chat.
// The portraits have no background: the site paints one of the avatar colours behind them (components/PlayerAvatar.tsx).
//
// Run: node scripts/build-avatars.mjs (from frontend/). The output is the same on every run (the seeds are fixed);
// AVATAR_SETS in src/config/avatars.ts and src/services/avatars.py name the same sets and counts, which tests check.

import {mkdirSync, readFileSync, rmSync, writeFileSync} from 'node:fs';
import {dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {Avatar, Style} from '@dicebear/core';

const HERE = dirname(fileURLToPath(import.meta.url));
const STYLES = join(HERE, '../node_modules/@dicebear/styles/src');
const OUT = join(HERE, '../public/assets/avatars');

/** Portraits per set: four rows of the picker's six columns. */
const PER_SET = 24;

const happy = (count) => Array.from({length: count}, (_, i) => `happy${String(i + 1).padStart(2, '0')}`);

/** Set id (the folder and the avatar code's prefix) -> the DiceBear style and the options that keep its faces friendly. */
const SETS = {
    lorelei: {style: 'lorelei', options: {mouthVariant: happy(18)}},
    notionists: {style: 'notionists', options: {gestureProbability: 0}},
    peeps: {
        style: 'open-peeps', options: {
            maskProbability: 0,
            expressionVariant: ['calm', 'cute', 'smile', 'smileLOL', 'lovingGrin1', 'lovingGrin2', 'cheeky',
                'eyesClosed', 'solemn', 'awe'],
        },
    },
    // The smiling mouths only (no tongue, drool or grimace), picked by eye from all thirty.
    adventurer: {
        style: 'adventurer',
        options: {mouthVariant: [1, 2, 5, 19, 22, 23, 25, 26, 27, 28, 29, 30].map((n) => `variant${String(n).padStart(2, '0')}`)},
    },
    micah: {style: 'micah', options: {mouthVariant: ['laughing', 'smile', 'smirk', 'pucker', 'surprised']}},
};

for (const [id, {style, options}] of Object.entries(SETS)) {
    const definition = new Style(JSON.parse(readFileSync(join(STYLES, `${style}.json`), 'utf8')));
    const folder = join(OUT, id);
    rmSync(folder, {recursive: true, force: true});
    mkdirSync(folder, {recursive: true});
    for (let n = 1; n <= PER_SET; n++) {
        const svg = new Avatar(definition, {...options, seed: `regence-${id}-${n}`}).toString();
        writeFileSync(join(folder, `${String(n).padStart(2, '0')}.svg`), `${svg}\n`);
    }
    console.log(`${id}: ${PER_SET} portraits`);
}
