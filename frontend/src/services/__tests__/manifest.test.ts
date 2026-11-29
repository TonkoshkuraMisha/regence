// The app manifest (task 24.2): every icon and screenshot file exists, and each screenshot's PNG size is the one the
// manifest lists - browsers drop a screenshot whose size differs (scripts/dev/build_pwa_screenshots.mjs makes them).

import {existsSync, readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {describe, expect, it} from 'vitest';

const PUBLIC = resolve(__dirname, '../../../public');
const manifest = JSON.parse(readFileSync(resolve(PUBLIC, 'manifest.webmanifest'), 'utf-8')) as {
    icons: { src: string }[];
    screenshots: { src: string; sizes: string; form_factor: string }[];
};

/** Width and height from a PNG header (the IHDR chunk right after the signature). */
function pngSize(file: string): string {
    const bytes = readFileSync(file);
    return `${bytes.readUInt32BE(16)}x${bytes.readUInt32BE(20)}`;
}

describe('manifest.webmanifest', () => {
    it('points at existing icons and screenshots', () => {
        for (const item of [...manifest.icons, ...manifest.screenshots]) {
            expect(existsSync(resolve(PUBLIC, `.${item.src}`)), item.src).toBe(true);
        }
    });

    it('lists the real size of every screenshot, one wide and one narrow', () => {
        for (const shot of manifest.screenshots) expect(pngSize(resolve(PUBLIC, `.${shot.src}`)), shot.src).toBe(shot.sizes);
        expect(manifest.screenshots.map((s) => s.form_factor).sort()).toEqual(['narrow', 'wide']);
    });
});
