// Errors are never silent (task 36.8): client code has no `.catch(() => undefined)`, `.catch(() => null)` or
// `.catch(() => {})` - a failure is either shown to the player (showFailure) or logged with its context
// (quietFailure), services/failures.ts. Tests are exempt: they may ignore what they do not check.

import {describe, expect, it} from 'vitest';

const SOURCES = import.meta.glob(['../**/*.{ts,tsx}', '!../**/__tests__/**', '!../test/**'],
    {query: '?raw', import: 'default', eager: true}) as Record<string, string>;
const SILENT = /\.catch\(\(\) => (undefined|null|\{\s*\})\)/;

describe('no silent catch', () => {
    it('every failed request is shown or logged with its context', () => {
        expect(Object.keys(SOURCES).length).toBeGreaterThan(100);
        const offenders = Object.entries(SOURCES).filter(([, text]) => SILENT.test(text)).map(([path]) => path);
        expect(offenders).toEqual([]);
    });
});
