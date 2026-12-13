// --- FILE: frontend/src/services/simuls.ts ---
// Simultaneous exhibitions (task 17.2): the list, opening a simul, joining and leaving, the host's start and cancel,
// the simul page. Requests go to /api/v1/simuls (routes in src/api/simuls.py, rules in src/services/simuls.py). The
// boards are correspondence games: their moves go through services/correspondence.ts.

import {apiRequest} from './http';

/** A simul card of the list (simuls._card). */
export interface SimulCard {
    id: number;
    host: string | null;
    host_color: 'white' | 'black';
    max_boards: number;
    players: number;
    status: 'open' | 'running' | 'finished';
    is_host: boolean;
    joined: boolean;
}

/** One board of a started simul. */
export interface SimulBoard {
    game_id: number;
    opponent: string | null;
    fen: string;
    turn: 'white' | 'black';
    status: 'active' | 'finished';
    result: '1-0' | '0-1' | '1/2-1/2' | null;
}

/** The simul page (simuls.view). */
export interface SimulView extends SimulCard {
    /** Players who joined, while the simul is open. */
    entrants: (string | null)[];
    boards: SimulBoard[];
    /** The host's points over the finished boards. */
    score: number;
    finished_boards: number;
    /** The viewer's own board, if the viewer plays in it. */
    my_game_id: number | null;
}

export interface SimulList {
    simuls: SimulCard[];
    min_boards: number;
    max_boards: number;
}

const request = <T>(path: string, init: RequestInit = {}) => apiRequest<T>(`/simuls${path}`, init);

export const simulsApi = {
    list: () => request<SimulList>(''),
    create: (boards: number, color: 'white' | 'black') =>
        request<SimulView>('', {method: 'POST', body: JSON.stringify({boards, color})}),
    get: (id: number) => request<SimulView>(`/${id}`),
    join: (id: number) => request<SimulView>(`/${id}/join`, {method: 'POST'}),
    leave: (id: number) => request<SimulView>(`/${id}/join`, {method: 'DELETE'}),
    start: (id: number) => request<SimulView>(`/${id}/start`, {method: 'POST'}),
    cancel: (id: number) => request<void>(`/${id}`, {method: 'DELETE'}),
    /** The host ends a running simul; the server draws every board still being played (task 45.17 B-6). */
    finish: (id: number) => request<SimulView>(`/${id}/finish`, {method: 'POST'}),
};
