// Errors are never silent (task 36.8): client code has no `.catch(() => undefined)`, `.catch(() => null)` or
// `.catch(() => {})` - a failure is either shown to the player (showFailure) or logged with its context
// (quietFailure), services/failures.ts. Tests are exempt: they may ignore what they do not check.

import {describe, expect, it} from 'vitest';

const SOURCES = import.meta.glob(['../**/*.{ts,tsx}', '!../**/__tests__/**', '!../test/**'],
    {query: '?raw', import: 'default', eager: true}) as Record<string, string>;
const SILENT = /\.catch\(\(\) => (undefined|null|\{\s*\})\)/;
// A failure turned into an empty value (task 48.12): .catch(() => setGames([])) shows "there is nothing" when the truth is
// "no connection". Setting an explicit failure state (setFailed(true)) is fine; an empty one needs LoadFailed or a notice.
const SWALLOWED = /\.catch\(\(\) => (alive && )?set[A-Z]\w*\((\[\]|null|false|0|''|\{\})\)/;

describe('no silent catch', () => {
    it('every failed request is shown or logged with its context', () => {
        expect(Object.keys(SOURCES).length).toBeGreaterThan(100);
        const offenders = Object.entries(SOURCES).filter(([, text]) => SILENT.test(text)).map(([path]) => path);
        expect(offenders).toEqual([]);
    });

    it('a failed load is never shown as an empty list (task 48.12)', () => {
        const offenders = Object.entries(SOURCES).filter(([, text]) => SWALLOWED.test(text)).map(([path]) => path);
        expect(offenders).toEqual([]);
        expect(SWALLOWED.test('.catch(() => alive && setGames([]))')).toBe(true);
        expect(SWALLOWED.test('.catch(() => setFailed(true))')).toBe(false);
    });
});
