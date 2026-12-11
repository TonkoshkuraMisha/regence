// --- FILE: frontend/src/i18n/format.ts ---
// The one place where dates and numbers become text (task 49.10). Every screen names a style from DATE_STYLES instead
// of its own pattern, and the text always follows the site's language - never the browser's (a date built with a bare
// toLocaleString() used to come out in the browser's language on a page in the other one). A new way to show a date is a
// new entry in the registry, not a pattern at the call site; tests/test_date_format_guard.py keeps the formatting calls
// here.
//
// Two engines, each kept where it was already used, so no screen changes its look: date-fns patterns (fixed order of
// parts, 24-hour time) and Intl presets (the locale decides the order and the clock). Strings are ISO dates from the
// server (parseISO: a date without a time is local midnight), numbers are epoch milliseconds. Intl formatters are cached
// per language and style - building one is the costly part.

import {format, parseISO} from 'date-fns';
import {enUS, uk as ukDateLocale, type Locale} from 'date-fns/locale';
import type {Language} from './core';

/** The date-fns locale of each site language (month and weekday names, `P` patterns); its code feeds Intl. */
export const DATE_LOCALES: Record<Language, Locale> = {en: enUS, uk: ukDateLocale};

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
    if (typeof value === 'string') return parseISO(value);
    return typeof value === 'number' ? new Date(value) : value;
}

/** A date as text in the given language and style. */
export function formatDate(language: Language, value: DateValue, style: DateStyle): string {
    const spec: DateStyleSpec = DATE_STYLES[style];
    const date = toDate(value);
    if ('pattern' in spec) return format(date, spec.pattern, {locale: DATE_LOCALES[language]});
    const key = `${language}:${style}`;
    let formatter = intlCache.get(key);
    if (!formatter) {
        formatter = new Intl.DateTimeFormat(DATE_LOCALES[language].code, spec.intl);
        intlCache.set(key, formatter);
    }
    return formatter.format(date);
}

/** A number as text in the given language (digit grouping: "12,345" / "12 345"). */
export function formatNumber(language: Language, value: number): string {
    let formatter = numberCache.get(language);
    if (!formatter) {
        formatter = new Intl.NumberFormat(DATE_LOCALES[language].code);
        numberCache.set(language, formatter);
    }
    return formatter.format(value);
}

/** The local calendar day as a key ("2026-12-11") - for grouping, not for display. */
export function dayKey(value: DateValue): string {
    return format(toDate(value), 'yyyy-MM-dd');
}
