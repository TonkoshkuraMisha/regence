// --- FILE: frontend/src/services/workout.ts ---
// Daily workout (task 22.2): today's plan - puzzles on weak themes, a trainer, repetitions.
// Endpoint GET /api/v1/workout (src/api/workout.py); the server counts steps from the actual training done today.
// Used by WorkoutPage.tsx and WeekSummaryCard.tsx. Request and errors - http.ts; both answers are checked on arrival
// against the server's rows (src/services/workout.py, weekly_summary.py; task 48.16): a broken one is the page's error
// line (the card is left out), not a crash.

import {apiChecked} from './http';
import {arrayOf, isBoolean, isNumber, isRecord, isString, nullable, shape} from './responseShape';
import type {Guard} from './responseShape';

/** Workout plan step; the kind (kind) determines which fields arrive and where the button leads. */
export type WorkoutStep =
    | { kind: 'puzzles'; themes: string[]; target: number; done: number }
    | { kind: 'trainer'; trainer: string; done: boolean }
    | { kind: 'repertoire'; due: number; repertoire_id: number | null; done: boolean }
    | { kind: 'mistake'; due: number; done: boolean };

/** Today's plan: date, whether fully done, streak of consecutive days and steps. */
export interface WorkoutPlan {
    date: string;
    complete: boolean;
    streak: number;
    steps: WorkoutStep[];
}

/** The fields of each step kind the server builds (src/services/workout.py), by kind. */
const STEP_GUARDS: Record<WorkoutStep['kind'], Guard<unknown>> = {
    puzzles: shape({themes: arrayOf(isString), target: isNumber, done: isNumber}),
    trainer: shape({trainer: isString, done: isBoolean}),
    repertoire: shape({due: isNumber, repertoire_id: nullable(isNumber), done: isBoolean}),
    mistake: shape({due: isNumber, done: isBoolean}),
};

/**
 * A plan step: a known kind must carry its fields; a kind a newer server adds is let through (the page shows nothing
 * for it), so that it does not make this client refuse the whole plan.
 */
const isWorkoutStep: Guard<WorkoutStep> = (value): value is WorkoutStep => {
    if (!isRecord(value) || !isString(value.kind)) return false;
    const guard = STEP_GUARDS[value.kind as WorkoutStep['kind']] as Guard<unknown> | undefined;
    return guard ? guard(value) : true;
};

/** Today's plan: the date, whether it is done, the streak and the steps. */
export const isWorkoutPlan: Guard<WorkoutPlan> = shape<WorkoutPlan>({
    date: isString, complete: isBoolean, streak: isNumber, steps: arrayOf(isWorkoutStep),
});

/** Loads today's plan; a server refusal - UiError with text by error code. */
export const fetchWorkoutPlan = () => apiChecked('/workout', isWorkoutPlan);

/** Summary of the last 7 days (GET /workout/week, src/services/weekly_summary.py) and advice as a code (weekly.advice.<code>). */
export interface WeekSummary {
    since: string;
    games: { total: number; wins: number; draws: number; losses: number; rating_delta: number };
    puzzles: { attempts: number; solved: number };
    days_active: number;
    streak: number;
    advice: 'comeback' | 'try_puzzles' | 'play_games' | 'review_losses' | 'keep_going';
}

/** The week's summary (src/services/weekly_summary.py); the advice code is checked as a string. */
export const isWeekSummary: Guard<WeekSummary> = shape<WeekSummary>({
    since: isString, days_active: isNumber, streak: isNumber, advice: isString,
    games: shape<WeekSummary['games']>({total: isNumber, wins: isNumber, draws: isNumber, losses: isNumber, rating_delta: isNumber}),
    puzzles: shape<WeekSummary['puzzles']>({attempts: isNumber, solved: isNumber}),
});

export const fetchWeekSummary = () => apiChecked('/workout/week', isWeekSummary);
