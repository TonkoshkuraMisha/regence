// --- FILE: frontend/src/services/activeGame.ts ---
// The player's live game, for the bar "your game is on" on every page off the board (task 48.24, owner decision
// 16.12.2026). Source: GET /profile/games/my-active (src/api/profile.py), the same snapshot the board restores a game
// from; only the fields the bar shows are read. No game, or an answer of another shape, is null: the bar is a hint, so a
// failed poll hides it instead of showing an error.
import {apiChecked} from './http';
import {quietFailure} from './failures';
import {isRecord} from './responseShape';
import type {Guard} from './responseShape';

/** The game the bar points to: its id and the opponent's name. */
export interface ActiveGame {
    gameId: number;
    opponent: string;
}

interface ActiveAnswer {
    active: boolean;
    game_id?: unknown;
    color?: unknown;
    white_username?: unknown;
    black_username?: unknown;
}

const isActiveAnswer: Guard<ActiveAnswer> = (value): value is ActiveAnswer =>
    isRecord(value) && typeof value.active === 'boolean';

/** The live game of the signed-in player, or null (none, or the poll failed). */
export async function fetchActiveGame(): Promise<ActiveGame | null> {
    const data = await apiChecked('/profile/games/my-active', isActiveAnswer).catch(quietFailure('active game bar'));
    if (!data?.active || typeof data.game_id !== 'number') return null;
    const opponent = data.color === 'white' ? data.black_username : data.white_username;
    return {gameId: data.game_id, opponent: typeof opponent === 'string' ? opponent : ''};
}
