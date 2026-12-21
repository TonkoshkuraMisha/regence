// The client's random id (task 48.13, step 33): a version 4 UUID that fits the server's limits for a command id (at most
// 64 characters) and a save id (8-64 of [A-Za-z0-9-]), different on every call, also where crypto.randomUUID is missing.

import {afterEach, describe, expect, it, vi} from 'vitest';
import {randomUuid} from '../randomId';

const UUID_V4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

describe('randomUuid', () => {
    afterEach(() => vi.unstubAllGlobals());

    it('is a version 4 UUID within the server limits, new on every call', () => {
        const id = randomUuid();
        expect(id).toMatch(UUID_V4);
        expect(id).toMatch(/^[A-Za-z0-9-]{8,64}$/);
        expect(randomUuid()).not.toBe(id);
    });

    it('works on a page without crypto.randomUUID (not a secure page)', () => {
        const getRandomValues = crypto.getRandomValues.bind(crypto);
        vi.stubGlobal('crypto', {getRandomValues});
        expect(randomUuid()).toMatch(UUID_V4);
    });
});
