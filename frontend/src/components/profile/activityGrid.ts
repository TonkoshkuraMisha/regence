// --- FILE: frontend/src/components/profile/activityGrid.ts ---
// The layout of the activity calendar (owner request 01.12.2026, like the contribution grid of code hosting sites):
// pure rules, no network. The server gives the period and the active days (GET /profile/{username}/activity,
// src/services/activity.py); here they become week columns, Monday on top, the oldest week on the left, and every day
// gets a shade level. Drawn by ActivityCalendar.tsx.

/** One day as the server sends it (only active days are sent). */
export interface ActivityDay {
    day: string;
    games: number;
    visited: boolean;
}

/** One cell of the grid: a day inside the period, or an empty slot before its first day / after its last. */
export interface ActivityCell {
    day: string | null;
    games: number;
    visited: boolean;
    level: ActivityLevel;
}

/** 0 nothing, 1 on the site without a game, 2-4 more and more games. */
export type ActivityLevel = 0 | 1 | 2 | 3 | 4;

/** The fewest games for levels 2, 3 and 4: one or two games, three to five, six and more. */
export const LEVEL_GAMES = [1, 3, 6] as const;

/** The shade level of a day. */
export function activityLevel(games: number, visited: boolean): ActivityLevel {
    if (games >= LEVEL_GAMES[2]) return 4;
    if (games >= LEVEL_GAMES[1]) return 3;
    if (games >= LEVEL_GAMES[0]) return 2;
    return visited ? 1 : 0;
}

const DAY_MS = 86_400_000;

/** A "YYYY-MM-DD" day as a UTC timestamp (the server counts days in UTC). */
function utc(day: string): number {
    return Date.UTC(Number(day.slice(0, 4)), Number(day.slice(5, 7)) - 1, Number(day.slice(8, 10)));
}

function iso(ms: number): string {
    return new Date(ms).toISOString().slice(0, 10);
}

/** Monday 0 ... Sunday 6. */
function weekday(ms: number): number {
    return (new Date(ms).getUTCDay() + 6) % 7;
}

/**
 * Week columns from `from` to `to` (inclusive): each column has seven cells, Monday first; slots outside the period are
 * empty. Also the total of games in the period.
 */
export function buildActivityWeeks(from: string, to: string, days: ActivityDay[]): { weeks: ActivityCell[][]; total: number } {
    const byDay = new Map(days.map((d) => [d.day, d]));
    const start = utc(from);
    const end = utc(to);
    const weeks: ActivityCell[][] = [];
    let week: ActivityCell[] = [];
    for (let i = 0; i < weekday(start); i += 1) week.push({day: null, games: 0, visited: false, level: 0});
    let total = 0;
    for (let ms = start; ms <= end; ms += DAY_MS) {
        const key = iso(ms);
        const found = byDay.get(key);
        const games = found?.games ?? 0;
        const visited = found?.visited ?? false;
        total += games;
        week.push({day: key, games, visited, level: activityLevel(games, visited)});
        if (week.length === 7) {
            weeks.push(week);
            week = [];
        }
    }
    if (week.length > 0) {
        while (week.length < 7) week.push({day: null, games: 0, visited: false, level: 0});
        weeks.push(week);
    }
    return {weeks, total};
}

/** The column where each month starts (its first day falls in that week), for the month labels above the grid. */
export function monthStarts(weeks: ActivityCell[][]): { column: number; month: number }[] {
    const out: { column: number; month: number }[] = [];
    weeks.forEach((week, column) => {
        const first = week.find((cell) => cell.day !== null && cell.day.endsWith('-01'));
        if (first?.day) out.push({column, month: Number(first.day.slice(5, 7)) - 1});
    });
    return out;
}

/** The newest `count` days of the grid, oldest first (the hall's one-line strip, owner bug report 19.12.2026). */
export function recentDays(weeks: ActivityCell[][], count: number): ActivityCell[] {
    return weeks.flat().filter((cell) => cell.day !== null).slice(-count);
}

/** The newest `count` week columns and the games inside them (the quarter shown on the main page). */
export function recentWeeks(weeks: ActivityCell[][], count: number): { weeks: ActivityCell[][]; total: number } {
    const recent = weeks.slice(-count);
    return {weeks: recent, total: recent.flat().reduce((sum, cell) => sum + cell.games, 0)};
}
