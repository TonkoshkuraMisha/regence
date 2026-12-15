// --- FILE: frontend/src/i18n/messages/datePatterns.ts ---
// What the date patterns of i18n/format.ts need from each site language: month names in the formatting case (the uk
// genitive "of December"), the ordinal day and the long date and time formats. Copied from the en-US and uk locales of
// date-fns (MIT, ATTRIBUTION.md), which the site used to ship for this; i18n/__tests__/format.test.ts compares the result
// with date-fns itself for every day of a year. A new language adds an entry here (and to LANGUAGES in core.ts).

import type {Language} from '../core';

/** What a pattern needs from a language: month names (the formatting case), the ordinal day and the long formats. */
export interface PatternLocale {
    readonly monthsShort: readonly string[];
    readonly monthsLong: readonly string[];
    readonly ordinalDay: (day: number) => string;
    /** The date-fns `PPP` (long date), `PP` (medium date) and `p` (short time) of the language. */
    readonly longDate: string;
    readonly mediumDate: string;
    readonly shortTime: string;
}

function englishOrdinal(day: number): string {
    const rem100 = day % 100;
    if (rem100 > 20 || rem100 < 10) {
        const suffix = ({1: 'st', 2: 'nd', 3: 'rd'} as Record<number, string>)[rem100 % 10];
        if (suffix) return `${day}${suffix}`;
    }
    return `${day}th`;
}

export const PATTERN_LOCALES: Record<Language, PatternLocale> = {
    en: {
        monthsShort: ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
        monthsLong: ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
            'November', 'December'],
        ordinalDay: englishOrdinal,
        longDate: 'MMMM do, y',
        mediumDate: 'MMM d, y',
        shortTime: 'h:mm a',
    },
    uk: {
        monthsShort: ['січ.', 'лют.', 'берез.', 'квіт.', 'трав.', 'черв.', 'лип.', 'серп.', 'верес.', 'жовт.', 'листоп.',
            'груд.'],
        monthsLong: ['січня', 'лютого', 'березня', 'квітня', 'травня', 'червня', 'липня', 'серпня', 'вересня', 'жовтня',
            'листопада', 'грудня'],
        ordinalDay: (day) => `${day}${day === 3 || day === 23 ? '-є' : '-е'}`,
        longDate: "do MMMM y 'р.'",
        mediumDate: "d MMM y 'р.'",
        shortTime: 'H:mm',
    },
};
