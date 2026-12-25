// --- FILE: frontend/src/services/endgameReviews.ts ---
// The review schedule of the endgame trainer (task 53.2): GET /api/v1/learn/endgame-reviews lists it and
// POST /api/v1/learn/endgame-reviews/{exercise id} records a finished attempt, solved or not (src/api/learn.py, table
// endgame_reviews). The server keeps the schedule and its clock decides what is due (src/services/endgame_review_rules.py:
// a position comes back after a day, a week, a month, then every quarter; a miss brings it back the next day). Without
// login nothing is stored. A refusal is a UiError by its code (endgame_review_limit), as http.ts makes it.

import {apiChecked} from './http';
import {arrayOf, isBoolean, isNumber, isString, nullable, shape} from './responseShape';

/** One exercise on the schedule: when it comes back (ISO, UTC), the interval it is on and whether it is due now. */
export interface EndgameReview {
    exercise_id: string;
    due_at: string;
    interval_days: number;
    due: boolean;
}

/** The player's schedule, the soonest first: how many exercises are due and when the next one not yet due comes back. */
export interface EndgameReviewSchedule {
    items: EndgameReview[];
    due: number;
    next_due_at: string | null;
}

const BASE = '/learn/endgame-reviews';

const isReview = shape<EndgameReview>({exercise_id: isString, due_at: isString, interval_days: isNumber, due: isBoolean});
const isSchedule = shape<EndgameReviewSchedule>({items: arrayOf(isReview), due: isNumber, next_due_at: nullable(isString)});

/** The signed-in player's review schedule. */
export function fetchEndgameReviews(token: string): Promise<EndgameReviewSchedule> {
    return apiChecked(BASE, isSchedule, {headers: {Authorization: `Bearer ${token}`}});
}

/** Record a finished attempt at an exercise; the answer is its place on the schedule after it. */
export function recordEndgameAttempt(token: string, exerciseId: string, solved: boolean): Promise<EndgameReview> {
    return apiChecked(`${BASE}/${encodeURIComponent(exerciseId)}`, isReview, {
        method: 'POST',
        headers: {Authorization: `Bearer ${token}`, 'Content-Type': 'application/json'},
        body: JSON.stringify({solved}),
    });
}
