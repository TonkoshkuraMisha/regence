// --- FILE: frontend/src/i18n/__tests__/format.test.ts ---
// The one date and number formatter (i18n/format.ts, task 49.10): every style follows the site's language, not the
// browser's, and each style gives exactly what the screen built by hand before, so moving a screen to it changes nothing
// a player sees.

import {describe, expect, it} from 'vitest';
import {DATE_STYLES, dayKey, formatDate, formatNumber, type DateStyle} from '../format';
import {LANGUAGES} from '../core';

// 11 Dec 2026, 14:05:09 local time: the pattern styles print local time.
const LOCAL = new Date(2026, 11, 11, 14, 5, 9);
const ISO = LOCAL.toISOString();

describe('date styles: patterns', () => {
    it.each([
        ['day', '11 Dec', '11 груд.'],
        ['dayTime', '11 Dec, 14:05', '11 груд., 14:05'],
        ['date', '11 Dec 2026', '11 груд. 2026'],
        ['dateTime', '11 Dec 2026, 14:05', '11 груд. 2026, 14:05'],
        ['long', 'December 11th, 2026', '11-е грудня 2026 р.'],
        ['time', '14:05', '14:05'],
    ] as const)('%s: "%s" in English, "%s" in Ukrainian', (style, en, uk) => {
        expect(formatDate('en', LOCAL, style)).toBe(en);
        expect(formatDate('uk', LOCAL, style)).toBe(uk);
    });

    it('an ISO string, a Date and epoch milliseconds give the same text', () => {
        expect(formatDate('en', ISO, 'dateTime')).toBe(formatDate('en', LOCAL, 'dateTime'));
        expect(formatDate('en', LOCAL.getTime(), 'dateTime')).toBe(formatDate('en', LOCAL, 'dateTime'));
    });
});

describe('date styles: Intl presets match what the screens built by hand', () => {
    it.each(LANGUAGES)('%s: numeric date and date-time are the locale defaults', (language) => {
        const code = language === 'en' ? 'en-US' : 'uk';
        expect(formatDate(language, ISO, 'numericDate')).toBe(LOCAL.toLocaleDateString(code));
        expect(formatDate(language, ISO, 'numericDateTime')).toBe(LOCAL.toLocaleString(code));
        expect(formatDate(language, ISO, 'short')).toBe(LOCAL.toLocaleString(code, {dateStyle: 'short', timeStyle: 'short'}));
    });

    it('the language, not the browser, decides: a custom tournament start reads differently in en and uk', () => {
        expect(formatDate('en', ISO, 'numericDateTime')).not.toBe(formatDate('uk', ISO, 'numericDateTime'));
        expect(formatDate('uk', ISO, 'numericDate')).toBe('11.12.2026');
    });

    it('the UTC styles name the calendar day whatever the local time zone', () => {
        const midnight = Date.UTC(2026, 11, 11);
        expect(formatDate('en', midnight, 'utcLongDay')).toBe('December 11, 2026');
        expect(formatDate('en', midnight, 'utcMonth')).toBe('Dec');
        expect(formatDate('en', midnight, 'utcWeekday')).toBe('Fri');
    });

    it('every style formats in every language', () => {
        for (const language of LANGUAGES) {
            for (const style of Object.keys(DATE_STYLES) as DateStyle[]) {
                expect(formatDate(language, ISO, style)).not.toBe('');
            }
        }
    });
});

describe('numbers and day keys', () => {
    it('numbers are grouped by the language', () => {
        expect(formatNumber('en', 12345)).toBe('12,345');
        expect(formatNumber('uk', 12345)).toBe((12345).toLocaleString('uk'));
        expect(formatNumber('en', 7)).toBe('7');
    });

    it('a day key is the local calendar day', () => {
        expect(dayKey(LOCAL)).toBe('2026-12-11');
        expect(dayKey(ISO)).toBe('2026-12-11');
    });
});
