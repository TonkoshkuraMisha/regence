// --- FILE: frontend/src/services/lobby.ts ---
// The lobby's open challenges (GET /profile/matchmaking/queue, src/api/profile.py from the matchmaker's Redis queue), polled
// by useGameSocket every 1.5 s together with the games in progress (services/watch.ts isLiveGameList). The rows are
// checked on arrival (task 48.16): a broken answer keeps the list the lobby showed instead of breaking it.

import type {QueuePlayer} from '../components/chessboard/types';
import {arrayOf, isBoolean, isNumber, isString, nullable, shape} from './responseShape';
import type {Guard} from './responseShape';

/** Lobby challenges path; the response is a list of QueuePlayer rows. */
export const QUEUE_PATH = '/profile/matchmaking/queue';

/**
 * An open challenge: the player (null name and rating - a child this viewer may not see, task 44.5) and the control; the
 * hidden mark, the rating flag and the category are checked when present.
 */
export const isQueuePlayerList: Guard<QueuePlayer[]> = arrayOf(shape<QueuePlayer>({
    user_id: isNumber, username: nullable(isString), rating: nullable(isNumber), base_time_ms: isNumber, increment_ms: isNumber,
}, {hidden: isBoolean, rated: isBoolean, category: isString, provisional: nullable(isBoolean)}));
