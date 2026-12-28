// --- FILE: frontend/src/components/profile/ActivityCalendar.tsx ---
// The activity calendar in a profile (owner request 01.12.2026, like the contribution grid of code hosting sites): a
// year of days as week columns, each day shaded by how many games the player finished; the player themselves also sees
// the days they were on the site without a game (the lightest shade). Data: GET /profile/{username}/activity
// (services/profile.ts, src/services/activity.py - visits are sent only to the player); layout and shade levels are the
// pure rules of activityGrid.ts. The newest week is on the right; on a narrow screen the grid scrolls inside its own
// strip and opens at the newest week. Under the grid: today's games, the current run of game days and the best run
// (computed by the server). The compact form (owner request 03.12.2026: the player's own calendar on the main page,
// in the left column of the game hall, Chessboard.tsx) shows only the last quarter (COMPACT_WEEKS) in small fixed cells
// with the numbers beside the grid and no legend (owner bug report 16.12.2026: the hall's calendar took a third of the
// column and left the lobby a strip with one row); the whole year stays in the profile. In the hall the compact form
// starts folded into a two-line strip - the last COMPACT_STRIP_DAYS days as cells and the numbers (owner bug report
// 19.12.2026: the lobby is what a player comes to the hall for); a click opens the quarter, and the choice is remembered
// in localStorage (COMPACT_OPEN_KEY).

import {useEffect, useMemo, useRef, useState} from 'react';
import {ChevronDown, ChevronUp} from 'lucide-react';
import {useI18n} from '../../i18n';
import {profileApi} from '../../services/profile';
import type {ActivityCalendarData} from '../../services/profile';
import {buildActivityWeeks, monthStarts, recentDays, recentWeeks} from './activityGrid';
import type {ActivityLevel} from './activityGrid';
import {quietFailure} from '../../services/failures';

/** Shades of the levels: an empty day, a visit without a game, then more and more games (greens of the logo's laurel). */
const LEVEL_COLORS: Record<ActivityLevel, string> = {
    0: '#3A2B1F',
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

/** Weeks shown by the compact form on the main page: one quarter (owner request 03.12.2026). */
const COMPACT_WEEKS = 13;
/** A cell's side in the compact form, px: the grid is about 90 px high, the numbers stand beside it. */
const COMPACT_CELL_PX = 10;
/** The compact form's reserved height, px (no jump when the data arrive): the grid with its month row and padding. */
const COMPACT_MIN_PX = 112;
/**
 * Days drawn as cells in the folded strip of the hall: two weeks beside the numbers. In the 320 px column (task 48.41) the
 * numbers wrap to a second line beside the cells instead of being cut with "...".
 */
const COMPACT_STRIP_DAYS = 14;
/** The folded strip's reserved height, px: two text lines and padding. */
const COMPACT_STRIP_PX = 46;
/** localStorage key: "1" - the player opened the quarter in the hall; anything else - the folded strip. */
const COMPACT_OPEN_KEY = 'regence_hall_calendar_open';

const readOpen = () => {
    try {
        return localStorage.getItem(COMPACT_OPEN_KEY) === '1';
    } catch {
        return false;   // storage blocked (a private window): the strip, the default
    }
};

/** The calendar block; nothing inside until the data arrive (its height is reserved, so the page does not jump). */
export function ActivityCalendar({username, compact = false}: { username: string; compact?: boolean }) {
    const {t, tp, date: formatDate} = useI18n();
    const [data, setData] = useState<ActivityCalendarData | null>(null);
    const [open, setOpen] = useState(readOpen);
    const strip = useRef<HTMLDivElement>(null);
    const toggle = () => {
        setOpen((was) => {
            try {
                localStorage.setItem(COMPACT_OPEN_KEY, was ? '0' : '1');
            } catch {
                // storage blocked: the choice lasts for this page only
            }
            return !was;
        });
    };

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
    const grid = useMemo(() => {
        if (!data?.from || !data.to || !Array.isArray(data.days)) return null;
        const year = buildActivityWeeks(data.from, data.to, data.days);
        return compact ? recentWeeks(year.weeks, COMPACT_WEEKS) : year;
    }, [data, compact]);
    const months = useMemo(() => (grid ? monthStarts(grid.weeks) : []), [grid]);

    useEffect(() => {
        if (strip.current) strip.current.scrollLeft = strip.current.scrollWidth;
    }, [grid]);

    // 2024-01-01 was a Monday: row r is that date plus r days.
    const weekdayLabel = (row: number) => formatDate(Date.UTC(2024, 0, 1 + row), 'utcWeekday');

    const label = (day: string, games: number, visited: boolean) => {
        const date = formatDate(asDate(day), 'utcLongDay');
        if (games > 0) return tp('profile.activity.dayGames', games, {date});
        return visited ? t('profile.activity.dayVisit', {date}) : t('profile.activity.dayNone', {date});
    };

    const stats = typeof data?.streak === 'number' ? (
        <div className={`flex gap-x-2 gap-y-0.5 min-w-0 ${compact ? 'flex-col' : 'flex-wrap'}`} data-testid="activity-stats"
             title={t('profile.activity.dayChanges')}>
            <span className="text-boxwood-light font-semibold">{tp('profile.activity.today', data.today_games ?? 0)}</span>
            <span>{tp('profile.activity.streak', data.streak)}</span>
            <span>{tp('profile.activity.bestStreak', data.best_streak ?? data.streak)}</span>
        </div>
    ) : <span/>;
    const title = grid && (
        <h3 className={`font-semibold text-boxwood-light ${compact ? 'text-xs' : 'text-sm mb-2'}`} data-testid="activity-total">
            {tp(compact ? 'profile.activity.titleQuarter' : 'profile.activity.title', grid.total)}
        </h3>
    );
    const gap = compact ? 2 : 3;
    const calendar = grid && (
        <div className="flex gap-1.5 min-w-0">
            <div className="grid grid-rows-7 text-[11px] text-boxwood/70 shrink-0" style={{paddingTop: MONTH_ROW_PX + gap, rowGap: gap}}
                 aria-hidden>
                {Array.from({length: 7}, (_, row) => (
                    <span key={row} className="leading-none flex items-center"
                          style={compact ? {height: COMPACT_CELL_PX, fontSize: 9} : undefined}>
                        {LABELLED_ROWS.includes(row) ? weekdayLabel(row) : ''}
                    </span>
                ))}
            </div>
            <div ref={strip} className={`overflow-x-auto min-w-0 pb-1 ${compact ? 'shrink-0' : 'flex-1'}`}>
                <div className="grid" style={{gap,
                    gridTemplateColumns: compact ? `repeat(${grid.weeks.length}, ${COMPACT_CELL_PX}px)`
                        : `repeat(${grid.weeks.length}, minmax(${MIN_CELL_PX}px, 1fr))`}}>
                    {grid.weeks.map((_, column) => {
                        const start = months.find((m) => m.column === column);
                        return (
                            <span key={`m${column}`} className="text-[11px] text-boxwood/70 whitespace-nowrap leading-none"
                                  // Compact: a zero-width label runs over the next narrow columns instead of widening its own.
                                  style={{height: MONTH_ROW_PX, gridColumn: column + 1, gridRow: 1, ...(compact ? {width: 0, fontSize: 10} : {})}} aria-hidden>
                                {start ? formatDate(Date.UTC(2024, start.month, 1), 'utcMonth') : ''}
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
    );

    const fold = grid && (
        <button type="button" onClick={toggle} aria-expanded={open} data-testid="activity-toggle"
                title={t(open ? 'profile.activity.hideQuarter' : 'profile.activity.showQuarter')}
                aria-label={t(open ? 'profile.activity.hideQuarter' : 'profile.activity.showQuarter')}
                className="ml-auto shrink-0 p-0.5 rounded text-boxwood/70 hover:text-amber-200 cursor-pointer">
            {open ? <ChevronUp size={14}/> : <ChevronDown size={14}/>}
        </button>
    );

    if (compact && !open) {
        // The hall, folded: the quarter's total and today's games, then the last two weeks and the runs (19.12).
        const days = grid ? recentDays(grid.weeks, COMPACT_STRIP_DAYS) : [];
        return (
            <section className="bg-room-dark border border-amber-900/60 rounded min-w-0 px-2.5 py-1.5 shrink-0 flex flex-col gap-1 text-[11px] text-boxwood/70"
                     style={{minHeight: COMPACT_STRIP_PX}} aria-label={t('profile.activity.label')} data-testid="activity-calendar">
                {grid && typeof data?.streak === 'number' && (
                    <>
                        <div className="flex items-center gap-2 min-w-0">
                            {title}
                            <span className="text-boxwood-light font-semibold min-w-0">{tp('profile.activity.today', data.today_games ?? 0)}</span>
                            {fold}
                        </div>
                        <div className="flex items-center gap-2 min-w-0" title={t('profile.activity.dayChanges')} data-testid="activity-stats">
                            <span className="flex gap-[2px] shrink-0" data-testid="activity-strip">
                                {days.map((cell) => cell.day && (
                                    <span key={cell.day} role="img" aria-label={label(cell.day, cell.games, cell.visited)}
                                          title={label(cell.day, cell.games, cell.visited)} data-level={cell.level} data-day={cell.day}
                                          className="rounded-[2px] border border-black/30"
                                          style={{width: COMPACT_CELL_PX, height: COMPACT_CELL_PX, backgroundColor: LEVEL_COLORS[cell.level]}}/>
                                ))}
                            </span>
                            <span className="min-w-0">
                                {tp('profile.activity.streak', data.streak)} · {tp('profile.activity.bestStreak', data.best_streak ?? data.streak)}
                            </span>
                        </div>
                    </>
                )}
            </section>
        );
    }

    if (compact) {
        // The hall, opened: the grid on the left, the title and the numbers beside it (owner bug report 16.12).
        return (
            <section className="bg-room-dark border border-amber-900/60 rounded min-w-0 px-2.5 py-2 shrink-0 flex gap-3 items-start"
                     style={{minHeight: COMPACT_MIN_PX}} aria-label={t('profile.activity.label')} data-testid="activity-calendar">
                {grid && (
                    <>
                        {calendar}
                        <div className="flex flex-col gap-1 min-w-0 text-[11px] text-boxwood/70 pt-0.5">
                            {title}
                            {stats}
                        </div>
                        {fold}
                    </>
                )}
            </section>
        );
    }

    return (
        <section className="bg-room-dark border border-amber-900/60 rounded min-w-0 px-3 py-2.5 min-h-[170px]"
                 aria-label={t('profile.activity.label')} data-testid="activity-calendar">
            {grid && (
                <>
                    {title}
                    {calendar}
                    <div className="flex items-center justify-between gap-2 mt-1.5 text-[11px] text-boxwood/70">
                        {stats}
                        <div className="flex items-center gap-1 shrink-0" aria-hidden>
                            {t('profile.activity.less')}
                            {([0, 1, 2, 3, 4] as const).map((level) => (
                                <span key={level} className="w-[11px] h-[11px] rounded-[2px] border border-black/30"
                                      style={{backgroundColor: LEVEL_COLORS[level]}}/>
                            ))}
                            {t('profile.activity.more')}
                        </div>
                    </div>
                </>
            )}
        </section>
    );
}
