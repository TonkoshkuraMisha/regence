// --- FILE: frontend/src/i18n/format.ts ---
// The one place where dates and numbers become text (task 49.10). Every screen names a style from DATE_STYLES instead
// of its own pattern, and the text always follows the site's language - never the browser's (a date built with a bare
// toLocaleString() used to come out in the browser's language on a page in the other one). A new way to show a date is a
// new entry in the registry, not a pattern at the call site; tests/test_date_format_guard.py keeps the formatting calls
// here.
//
// Two engines, each kept where it was already used, so no screen changes its look: patterns (fixed order of parts,
// 24-hour time) and Intl presets (the locale decides the order and the clock). The patterns use the token language of
// date-fns, and the names, ordinals and long formats (messages/datePatterns.ts) are copied from its en-US and uk locales:
// the library itself is not shipped, so it stays out of the first load (task 48.10, ~10 KB compressed).
// i18n/__tests__/format.test.ts formats every pattern style for every day of a year and every hour with date-fns and
// with this module and requires the same text, so a new style with a token this formatter does not know fails there.
// Strings are ISO dates from the server (a date without a time is local midnight, as date-fns parseISO reads it),
// numbers are epoch milliseconds. Intl formatters are cached per language and style - building one is the costly part.

import type {Language} from './core';
import {PATTERN_LOCALES, type PatternLocale} from './messages/datePatterns';

/** The Intl locale of each site language: month and weekday names and the order of the Intl presets. */
const INTL_LOCALES: Record<Language, string> = {en: 'en-US', uk: 'uk'};

const pad = (value: number, width = 2) => String(value).padStart(width, '0');

/** Each pattern token: what it prints of a local date. */
const TOKENS: Record<string, (date: Date, locale: PatternLocale) => string> = {
    d: (date) => String(date.getDate()),
    dd: (date) => pad(date.getDate()),
    do: (date, locale) => locale.ordinalDay(date.getDate()),
    MM: (date) => pad(date.getMonth() + 1),
    MMM: (date, locale) => locale.monthsShort[date.getMonth()],
    MMMM: (date, locale) => locale.monthsLong[date.getMonth()],
    y: (date) => String(date.getFullYear()),
    yyyy: (date) => pad(date.getFullYear(), 4),
    H: (date) => String(date.getHours()),
    HH: (date) => pad(date.getHours()),
    h: (date) => String(date.getHours() % 12 || 12),
    mm: (date) => pad(date.getMinutes()),
    a: (date) => (date.getHours() < 12 ? 'AM' : 'PM'),
};

/** A quoted literal, a run of one letter, or anything else (spaces, commas, colons). */
const PATTERN_PARTS = /'[^']*'|([A-Za-z])\1*o?|[^A-Za-z']+/g;

/** A local date as text by a date-fns style pattern; a token this module does not know is an error, not a guess. */
function formatPattern(date: Date, pattern: string, language: Language): string {
    if (Number.isNaN(date.getTime())) throw new RangeError('Invalid time value');
    const locale = PATTERN_LOCALES[language];
    const expanded = pattern.replace('PPp', `${locale.mediumDate}, ${locale.shortTime}`).replace('PPP', locale.longDate);
    return expanded.replace(PATTERN_PARTS, (part) => {
        if (part.startsWith("'")) return part.slice(1, -1);
        if (!/[A-Za-z]/.test(part)) return part;
        const token = TOKENS[part];
        if (!token) throw new Error(`unsupported date pattern token: ${part}`);
        return token(date, locale);
    });
}

/** A calendar day with no time ("2026-12-11"): local midnight, as date-fns parseISO reads it, not UTC midnight. */
const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;

/** An ISO date or date-time from the server as a Date; fractions past milliseconds (Python's microseconds) are cut. */
function parseIso(text: string): Date {
    const day = DATE_ONLY.exec(text);
    if (day) return new Date(Number(day[1]), Number(day[2]) - 1, Number(day[3]));
    return new Date(text.replace(' ', 'T').replace(/(\.\d{3})\d+/, '$1'));
}

type DateStyleSpec = { pattern: string } | { intl: Intl.DateTimeFormatOptions };

/** Every way the site shows a date or time; the comment names an example and the screens that use it. */
export const DATE_STYLES = {
    /** "11 Dec" - puzzle history, the profile's game list. */
    day: {pattern: 'd MMM'},
    /** "11 Dec, 14:05" - correspondence deadlines, daily import. */
    dayTime: {pattern: 'd MMM, HH:mm'},
    /** "11 Dec 2026" - game dates, import lists, the transparency report. */
    date: {pattern: 'd MMM yyyy'},
    /** "11 Dec 2026, 14:05" - devices and sessions. */
    dateTime: {pattern: 'd MMM yyyy, HH:mm'},
    /** "December 11th, 2026" - member since. */
    long: {pattern: 'PPP'},
    /** "December 11th, 2026, 14:05" - a game's full date in the profile. */
    longTime: {pattern: 'PPP, HH:mm'},
    /** "Dec 11, 2026, 2:05 PM" - the end of a correspondence vacation. */
    mediumTime: {pattern: 'PPp'},
    /** "14:05" - a game's time in the profile. */
    time: {pattern: 'HH:mm'},
    /** "12/11/2026" - the locale's numeric date: invites, homework, tournament cards. */
    numericDate: {intl: {year: 'numeric', month: 'numeric', day: 'numeric'}},
    /** "12/11/2026, 2:05:09 PM" - the locale's numeric date and time: custom tournaments, beta feedback. */
    numericDateTime: {intl: {year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric', second: 'numeric'}},
    /** "12/11/26, 2:05 PM" - feed, messages, the moderation log. */
    short: {intl: {dateStyle: 'short', timeStyle: 'short'}},
    /** "Fri 14:05" - the maintenance banner. */
    weekdayTime: {intl: {weekday: 'short', hour: '2-digit', minute: '2-digit'}},
    /** "Fri, Dec 11, 14:05" - conference matches. */
    weekdayDayTime: {intl: {weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'}},
    /** "December 11, 2026" of a UTC calendar day - the activity calendar. */
    utcLongDay: {intl: {day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC'}},
    /** "Dec" of a UTC calendar day - the activity calendar's month labels. */
    utcMonth: {intl: {month: 'short', timeZone: 'UTC'}},
    /** "Fri" of a UTC calendar day - the activity calendar's weekday labels. */
    utcWeekday: {intl: {weekday: 'short', timeZone: 'UTC'}},
} satisfies Record<string, DateStyleSpec>;

export type DateStyle = keyof typeof DATE_STYLES;

/** A date as the server or the client holds it: an ISO string, a Date, or epoch milliseconds. */
export type DateValue = string | Date | number;

const intlCache = new Map<string, Intl.DateTimeFormat>();
const numberCache = new Map<Language, Intl.NumberFormat>();

function toDate(value: DateValue): Date {
    if (typeof value === 'string') return parseIso(value);
    return typeof value === 'number' ? new Date(value) : value;
}

/** A date as text in the given language and style. */
export function formatDate(language: Language, value: DateValue, style: DateStyle): string {
    const spec: DateStyleSpec = DATE_STYLES[style];
    const date = toDate(value);
    if ('pattern' in spec) return formatPattern(date, spec.pattern, language);
    const key = `${language}:${style}`;
    let formatter = intlCache.get(key);
    if (!formatter) {
        formatter = new Intl.DateTimeFormat(INTL_LOCALES[language], spec.intl);
        intlCache.set(key, formatter);
    }
    return formatter.format(date);
}

/** A number as text in the given language (digit grouping: "12,345" / "12 345"). */
export function formatNumber(language: Language, value: number): string {
    let formatter = numberCache.get(language);
    if (!formatter) {
        formatter = new Intl.NumberFormat(INTL_LOCALES[language]);
        numberCache.set(language, formatter);
    }
    return formatter.format(value);
}

/** The local calendar day as a key ("2026-12-11") - for grouping, not for display. */
export function dayKey(value: DateValue): string {
    return formatPattern(toDate(value), 'yyyy-MM-dd', 'en');
}
