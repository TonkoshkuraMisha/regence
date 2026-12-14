// --- FILE: frontend/src/services/__tests__/responseShape.test.ts ---
// Shape guards of server answers (services/responseShape.ts, task 48.16) and the check of one's own profile.

import {describe, expect, it} from 'vitest';
import {isOwnAccount} from '../account';
import {arrayOf, isBoolean, isNumber, isRecord, isString, nullable, shape} from '../responseShape';

describe('responseShape', () => {
    it('scalars: a finite number, a string, a boolean', () => {
        expect(isNumber(1.5)).toBe(true);
        expect(isNumber(Number.NaN)).toBe(false);
        expect(isNumber('1')).toBe(false);
        expect(isString('')).toBe(true);
        expect(isBoolean(false)).toBe(true);
        expect(isBoolean(0)).toBe(false);
    });

    it('a record is a plain object, not null or an array', () => {
        expect(isRecord({})).toBe(true);
        expect(isRecord(null)).toBe(false);
        expect(isRecord([])).toBe(false);
    });

    it('nullable and arrayOf', () => {
        expect(nullable(isString)(null)).toBe(true);
        expect(nullable(isString)(undefined)).toBe(false);
        expect(arrayOf(isNumber)([1, 2])).toBe(true);
        expect(arrayOf(isNumber)([1, '2'])).toBe(false);
        expect(arrayOf(isNumber)({length: 0})).toBe(false);
    });

    it('shape: required fields must fit, optional ones may be missing, unnamed ones are not checked', () => {
        const guard = shape<{id: number; name?: string}>({id: isNumber}, {name: isString});
        expect(guard({id: 1})).toBe(true);
        expect(guard({id: 1, name: 'Ann', extra: [1]})).toBe(true);
        expect(guard({id: 1, name: 5})).toBe(false);
        expect(guard({name: 'Ann'})).toBe(false);
        expect(guard('id')).toBe(false);
    });
});

describe('isOwnAccount', () => {
    it("the server's profile fits", () => {
        expect(isOwnAccount({
            id: 7, username: 'Ann', blitz_rating: 1500, bullet_rating: 1400, email: null, avatar: null,
            translation_helper: false, show_presence: true, kid_mode: false, kid_guardian_code: false, provisional: ['bullet'],
        })).toBe(true);
    });

    it('a field of the wrong type does not', () => {
        expect(isOwnAccount({id: '7', username: 'Ann'})).toBe(false);
        expect(isOwnAccount({id: 7, blitz_rating: '1500'})).toBe(false);
        expect(isOwnAccount({id: 7, kid_mode: 'yes'})).toBe(false);
        expect(isOwnAccount(null)).toBe(false);
    });
});
