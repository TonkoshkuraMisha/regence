// --- FILE: frontend/src/services/lobby.ts ---
// The lobby's open challenges (GET /profile/matchmaking/queue, src/api/profile.py from the matchmaker's Redis queue), polled
// by useGameSocket every 1.5 s together with the games in progress (services/watch.ts isLiveGameList). The rows are
// checked on arrival (task 48.16): a broken answer keeps the list the lobby showed instead of breaking it.

import type {QueuePlayer, RatingStakes} from '../components/chessboard/types';
import {arrayOf, isBoolean, isNumber, isString, nullable, shape} from './responseShape';
import type {Guard} from './responseShape';

/** Lobby challenges path; the response is a list of QueuePlayer rows. */
export const QUEUE_PATH = '/profile/matchmaking/queue';

/** What a rated challenge would give the viewer for a win, a draw and a loss (task 53.13). */
const isStakes: Guard<RatingStakes> = shape<RatingStakes>({win: isNumber, draw: isNumber, loss: isNumber});

/**
 * An open challenge: the player (null id, name and rating - a child this viewer may not see, tasks 44.5 and 39.214a), the
 * ticket it is accepted by and the control; the hidden mark, the rating flag, the category and the viewer's stakes are
 * checked when present.
 */
export const isQueuePlayerList: Guard<QueuePlayer[]> = arrayOf(shape<QueuePlayer>({
    user_id: nullable(isNumber), ticket: isString, username: nullable(isString), rating: nullable(isNumber), base_time_ms: isNumber, increment_ms: isNumber,
}, {hidden: isBoolean, rated: isBoolean, category: isString, provisional: nullable(isBoolean), stakes: isStakes}));
