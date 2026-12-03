// --- FILE: frontend/src/services/correspondence.ts ---
// Correspondence games (task 17.2): the player's page (games in progress and finished, challenges), challenges, moves,
// resignation and draws. All requests go to /api/v1/correspondence (routes in src/api/correspondence.py); the moves, the
// deadlines and the results are checked and computed by the server (src/services/correspondence.py), the client shows them.

import {apiRequest} from './http';

/** One player of a game. */
export interface CorrespondencePlayer {
    id: number;
    username: string | null;
}

/** A game as the server builds it (correspondence.view). */
export interface CorrespondenceGame {
    id: number;
    white: CorrespondencePlayer;
    black: CorrespondencePlayer;
    /** The main line in UCI. */
    moves: string[];
    fen: string;
    turn: 'white' | 'black';
    /** The viewer's colour; null for a spectator. */
    my_color: 'white' | 'black' | null;
    my_turn: boolean;
    /** Days per move; null - a simul board without a deadline. */
    days_per_move: number | null;
    status: 'active' | 'finished';
    /** When the side to move loses on time (ISO, UTC); null once the game is over. */
    turn_deadline: string | null;
    /** The colour that offered a draw and waits for an answer. */
    draw_offer: 'white' | 'black' | null;
    result: '1-0' | '0-1' | '1/2-1/2' | null;
    termination: string | null;
    /** The finished copy in the game archive (/game/{id}); null while the game is in progress. */
    game_id: number | null;
    /** The simul this board belongs to (services/simuls.ts); null - an ordinary correspondence game. */
    simul_id?: number | null;
}

export type ChallengeColor = 'white' | 'black' | 'random';

/** A challenge: to a player (to) or open (to null). */
export interface CorrespondenceChallenge {
    id: number;
    from: string | null;
    to: string | null;
    days: number;
    color: ChallengeColor;
    created_at: string | null;
}

/** The player's correspondence vacation (task 35.19): the yearly allowance, the days left, the end of one in progress. */
export interface VacationState {
    days_per_year: number;
    days_left: number;
    /** ISO time the vacation in progress ends; null - not on vacation. */
    until: string | null;
}

/** The player's correspondence page. */
export interface CorrespondenceOverview {
    active: CorrespondenceGame[];
    finished: CorrespondenceGame[];
    incoming: CorrespondenceChallenge[];
    outgoing: CorrespondenceChallenge[];
    open: CorrespondenceChallenge[];
    /** The days per move a challenge may offer. */
    days_options: number[];
    vacation: VacationState;
}

const request = <T>(path: string, init: RequestInit = {}) => apiRequest<T>(`/correspondence${path}`, init);
const post = <T>(path: string, body?: unknown) => request<T>(path, {
    method: 'POST', ...(body === undefined ? {} : {body: JSON.stringify(body)}),
});

export const correspondenceApi = {
    overview: () => request<CorrespondenceOverview>(''),
    /** opponent null — an open challenge anyone may accept. */
    challenge: (opponent: string | null, days: number, color: ChallengeColor) =>
        post<CorrespondenceChallenge>('/challenges', {opponent, days, color}),
    accept: (id: number) => post<CorrespondenceGame>(`/challenges/${id}/accept`),
    /** The author cancels, the addressee declines. */
    withdraw: (id: number) => request<void>(`/challenges/${id}`, {method: 'DELETE'}),
    game: (id: number) => request<CorrespondenceGame>(`/games/${id}`),
    /** ply — how many moves the page shows: a move from an outdated page is refused (move_out_of_sync). */
    move: (id: number, move: string, ply: number) => post<CorrespondenceGame>(`/games/${id}/move`, {move, ply}),
    resign: (id: number) => post<CorrespondenceGame>(`/games/${id}/resign`),
    /** Offer a draw, or accept the opponent's offer. */
    draw: (id: number) => post<CorrespondenceGame>(`/games/${id}/draw`),
    declineDraw: (id: number) => post<CorrespondenceGame>(`/games/${id}/draw/decline`),
    /** Book a vacation of whole days from now; the deadlines stop for its length (task 35.19). */
    vacation: (days: number) => post<VacationState>('/vacation', {days}),
};
