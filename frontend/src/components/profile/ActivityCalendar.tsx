// --- FILE: frontend/src/components/profile/ActivityCalendar.tsx ---
// The activity calendar in a profile (owner request 01.12.2026, like the contribution grid of code hosting sites): a
// year of days as week columns, each day shaded by how many games the player finished; the player themselves also sees
// the days they were on the site without a game (the lightest shade). Data: GET /profile/{username}/activity
// (services/profile.ts, src/services/activity.py - visits are sent only to the player); layout and shade levels are the
// pure rules of activityGrid.ts. The newest week is on the right; on a narrow screen the grid scrolls inside its own
// strip and opens at the newest week.

import {useEffect, useMemo, useRef, useState} from 'react';
import {useI18n} from '../../i18n';
import {profileApi} from '../../services/profile';
import type {ActivityCalendarData} from '../../services/profile';
import {buildActivityWeeks, monthStarts} from './activityGrid';
import type {ActivityLevel} from './activityGrid';
import {quietFailure} from '../../services/failures';

/** Shades of the levels: an empty day, a visit without a game, then more and more games (greens of the logo's laurel). */
const LEVEL_COLORS: Record<ActivityLevel, string> = {
    0: '#2A1E15',
    1: '#3B5A2E',
    2: '#2F8A4A',
    3: '#4DB76A',
    4: '#8BE07A',
};
/** The rows that carry a weekday label (Monday, Wednesday, Friday), as on the familiar grid. */
const LABELLED_ROWS = [0, 2, 4];
/** A cell's smallest side, px: below it the grid scrolls instead of shrinking. */
const MIN_CELL_PX = 10;
/** Height of the month-label row, px (the weekday column is shifted down by it). */
const MONTH_ROW_PX = 15;

/** A day "YYYY-MM-DD" as a UTC date for the formatter. */
const asDate = (day: string) => new Date(`${day}T00:00:00Z`);

/** The calendar block; nothing inside until the data arrive (its height is reserved, so the page does not jump). */
export function ActivityCalendar({username}: { username: string }) {
    const {t, tp, language} = useI18n();
    const [data, setData] = useState<ActivityCalendarData | null>(null);
    const strip = useRef<HTMLDivElement>(null);

    useEffect(() => {
        let alive = true;
        profileApi.activity(username).then((value) => {
            if (alive) setData(value);
        }).catch(quietFailure('activity calendar'));
        return () => {
            alive = false;
        };
    }, [username]);

    // An answer without the period or the days (an old server, a failed request) draws no grid instead of breaking the profile.
    const grid = useMemo(() => (data?.from && data.to && Array.isArray(data.days) ? buildActivityWeeks(data.from, data.to, data.days) : null),
        [data]);
    const months = useMemo(() => (grid ? monthStarts(grid.weeks) : []), [grid]);

    useEffect(() => {
        if (strip.current) strip.current.scrollLeft = strip.current.scrollWidth;
    }, [grid]);

    const dayFormat = useMemo(() => new Intl.DateTimeFormat(language, {day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC'}),
        [language]);
    const monthFormat = useMemo(() => new Intl.DateTimeFormat(language, {month: 'short', timeZone: 'UTC'}), [language]);
    const weekdayFormat = useMemo(() => new Intl.DateTimeFormat(language, {weekday: 'short', timeZone: 'UTC'}), [language]);
    // 2024-01-01 was a Monday: row r is that date plus r days.
    const weekdayLabel = (row: number) => weekdayFormat.format(new Date(Date.UTC(2024, 0, 1 + row)));

    const label = (day: string, games: number, visited: boolean) => {
        const date = dayFormat.format(asDate(day));
        if (games > 0) return tp('profile.activity.dayGames', games, {date});
        return visited ? t('profile.activity.dayVisit', {date}) : t('profile.activity.dayNone', {date});
    };

    return (
        <section className="bg-[#1A120B] border border-amber-900/60 rounded px-3 py-2.5 min-h-[170px] min-w-0"
                 aria-label={t('profile.activity.label')} data-testid="activity-calendar">
            {grid && (
                <>
                    <h3 className="text-sm font-semibold text-boxwood-light mb-2" data-testid="activity-total">
                        {tp('profile.activity.title', grid.total)}
                    </h3>
                    <div className="flex gap-1.5 min-w-0">
                        <div className="grid grid-rows-7 gap-[3px] text-[11px] text-boxwood/70 shrink-0" style={{paddingTop: MONTH_ROW_PX + 3}}
                             aria-hidden>
                            {Array.from({length: 7}, (_, row) => (
                                <span key={row} className="leading-none flex items-center">
                                    {LABELLED_ROWS.includes(row) ? weekdayLabel(row) : ''}
                                </span>
                            ))}
                        </div>
                        <div ref={strip} className="overflow-x-auto min-w-0 flex-1 pb-1">
                            <div className="grid gap-[3px]"
                                 style={{gridTemplateColumns: `repeat(${grid.weeks.length}, minmax(${MIN_CELL_PX}px, 1fr))`}}>
                                {grid.weeks.map((_, column) => {
                                    const start = months.find((m) => m.column === column);
                                    return (
                                        <span key={`m${column}`} className="text-[11px] text-boxwood/70 whitespace-nowrap leading-none"
                                              style={{height: MONTH_ROW_PX, gridColumn: column + 1, gridRow: 1}} aria-hidden>
                                            {start ? monthFormat.format(new Date(Date.UTC(2024, start.month, 1))) : ''}
                                        </span>
                                    );
                                })}
                                {grid.weeks.map((week, column) => week.map((cell, row) => (cell.day === null ? (
                                    <span key={`${column}-${row}`} style={{gridColumn: column + 1, gridRow: row + 2}}/>
                                ) : (
                                    <span key={cell.day} role="img" aria-label={label(cell.day, cell.games, cell.visited)}
                                          title={label(cell.day, cell.games, cell.visited)} data-level={cell.level} data-day={cell.day}
                                          className="aspect-square rounded-[2px] border border-black/30"
                                          style={{gridColumn: column + 1, gridRow: row + 2, backgroundColor: LEVEL_COLORS[cell.level]}}/>
                                ))))}
                            </div>
                        </div>
                    </div>
                    <div className="flex items-center justify-end gap-1 mt-1.5 text-[11px] text-boxwood/70" aria-hidden>
                        {t('profile.activity.less')}
                        {([0, 1, 2, 3, 4] as const).map((level) => (
                            <span key={level} className="w-[11px] h-[11px] rounded-[2px] border border-black/30"
                                  style={{backgroundColor: LEVEL_COLORS[level]}}/>
                        ))}
                        {t('profile.activity.more')}
                    </div>
                </>
            )}
        </section>
    );
}
