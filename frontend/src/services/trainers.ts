// --- FILE: frontend/src/services/trainers.ts ---
// Trainers (task 19.1): attempt results, personal records and history for the chart (/api/v1/trainers). Trainers work
// without sign-in, but results are not saved.
// Routes - src/api/trainers.py, table trainer_results. The trainers themselves are computed on the client
// (frontend/src/trainers/), so the server only validates value bounds: records are personal and do not affect rating.
// The answers are checked on arrival against the rows src/api/trainers.py builds (task 48.16): a broken one is left out
// (records and the chart are quiet extras), not a crash of the trainer.

import {apiChecked} from './http';
import {arrayOf, isBoolean, isNumber, isString, recordOf, shape} from './responseShape';
import type {Guard} from './responseShape';

/** Trainer codes - the same as the server accepts: results and records are stored under the code. */
export const TRAINER_IDS = ['quiet_path', 'knight_route', 'double_strike', 'tail',
    'coord_find', 'coord_name', 'coord_color', 'coord_diagonal', 'memory_position', 'memory_game',
    'board_placement', 'knight_tour', 'blind_move', 'blind_where',
    'calc_checks', 'calc_exchange', 'calc_distance', 'calc_square', 'calc_eval', 'calc_compare', 'structure_quiz', 'plan_quiz', 'miniatures',
    'position_plan'] as const;
export type TrainerId = typeof TRAINER_IDS[number];

/** Result of one attempt, computed on the client: level, score, time and number of mistakes. */
export interface TrainerAttempt {
    trainer: TrainerId;
    level: number;
    score: number;
    time_ms: number;
    mistakes: number;
}

/** Trainer personal record: best result, highest level passed and number of attempts. */
export interface TrainerRecord {
    best: number;
    max_level: number;
    attempts: number;
}

/** One past attempt of a trainer, for the chart. */
export interface TrainerResult {
    level: number;
    score: number;
    time_ms: number;
    mistakes: number;
    created_at: string;
}

/** A saved attempt: whether the level's record was broken and the record after it. */
const isSaved: Guard<{ record: boolean; best: number }> = shape<{ record: boolean; best: number }>({record: isBoolean, best: isNumber});

/** The player's records by trainer code (a code a newer server adds is kept, the page looks up only its own). */
export const isTrainerRecords: Guard<{ records: Partial<Record<TrainerId, TrainerRecord>> }> = shape({
    records: recordOf(shape<TrainerRecord>({best: isNumber, max_level: isNumber, attempts: isNumber})),
});

/** A trainer's latest results, oldest first. */
export const isTrainerHistory: Guard<{ results: TrainerResult[] }> = shape<{ results: TrainerResult[] }>({
    results: arrayOf(shape<TrainerResult>({level: isNumber, score: isNumber, time_ms: isNumber, mistakes: isNumber, created_at: isString})),
});

/** Request to /api/v1/trainers via the shared http.ts wrapper (token, JSON, errors), checked by `guard`. */
const call = <T>(path: string, guard: Guard<T>, init: RequestInit = {}) => apiChecked(`/trainers${path}`, guard, init);

export const trainersApi = {
    /** Save an attempt; record - whether the level's personal record was broken, best - the record after it. */
    save: (attempt: TrainerAttempt) => call('/results', isSaved, {
        method: 'POST', body: JSON.stringify(attempt),
    }),
    records: () => call('/records', isTrainerRecords),
    /** Latest trainer results - for the chart, oldest first. */
    history: (trainer: TrainerId) => call(`/history/${trainer}`, isTrainerHistory),
};
