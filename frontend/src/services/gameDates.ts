// --- FILE: frontend/src/services/gameDates.ts ---
// Game date for lists and viewing. Taken from the PGN Date header: for historical games the month and day are often
// unknown, and «1860.??.??» is shown as «1860»; an unknown year («????») — there is no date from the PGN. Then — the server's
// game end time (finished_at, ISO), in the «date» style of i18n/format.ts in the player's language. No network needed.
// Called by Profile.tsx, ChampionGames.tsx and GameViewer.tsx — each has its own text for the case when there is no date.

import {formatDate} from '../i18n/format';
import type {Language} from '../i18n/core';

/** Date from the PGN header without unknown parts; null — there is no date or the year is unknown. */
export function pgnDisplayDate(pgnDate: string | null | undefined): string | null {
    if (!pgnDate || pgnDate.includes('????')) return null;
    return pgnDate.replace(/\?/g, '').replace(/\.+$/, '');
}

/** Game date for display: from the PGN, otherwise from finished_at; null — neither exists. */
export function gameDisplayDate(pgnDate: string | null | undefined, finishedAt: string | null | undefined,
                                language: Language): string | null {
    return pgnDisplayDate(pgnDate) ?? (finishedAt ? formatDate(language, finishedAt, 'date') : null);
}
