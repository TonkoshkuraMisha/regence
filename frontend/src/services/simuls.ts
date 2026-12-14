// --- FILE: frontend/src/services/simuls.ts ---
// Simultaneous exhibitions (task 17.2): the list, opening a simul, joining and leaving, the host's start and cancel,
// the simul page. Requests go to /api/v1/simuls (routes in src/api/simuls.py, rules in src/services/simuls.py). The
// boards are correspondence games: their moves go through services/correspondence.ts. The list and the simul page (which
// polls it) are checked on arrival against the shapes src/services/simuls.py builds (_card, view; task 48.16).

import {apiChecked, apiRequest} from './http';
import {arrayOf, isBoolean, isNumber, isString, nullable, shape} from './responseShape';
import type {Guard} from './responseShape';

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

/** The fields of a simul card (simuls._card); the page and the list read every one of them. */
const SIMUL_CARD = {
    id: isNumber, host: nullable(isString), host_color: isString, max_boards: isNumber, players: isNumber,
    status: isString, is_host: isBoolean, joined: isBoolean,
};

/** A board of a started simul: a correspondence game with its position, whose move and the result. */
const isSimulBoard: Guard<SimulBoard> = shape<SimulBoard>({
    game_id: isNumber, opponent: nullable(isString), fen: isString, turn: isString, status: isString,
    result: nullable(isString),
});

/** The simul page (simuls.view): the card, the entrants, the boards, the host's score and the viewer's own board. */
export const isSimulView: Guard<SimulView> = shape<SimulView>({
    ...SIMUL_CARD, entrants: arrayOf(nullable(isString)), boards: arrayOf(isSimulBoard), score: isNumber,
    finished_boards: isNumber, my_game_id: nullable(isNumber),
});

/** The simul list with the allowed board counts. */
export const isSimulList: Guard<SimulList> = shape<SimulList>({
    simuls: arrayOf(shape<SimulCard>(SIMUL_CARD)), min_boards: isNumber, max_boards: isNumber,
});

export const simulsApi = {
    list: () => apiChecked('/simuls', isSimulList),
    create: (boards: number, color: 'white' | 'black') =>
        request<SimulView>('', {method: 'POST', body: JSON.stringify({boards, color})}),
    get: (id: number) => apiChecked(`/simuls/${id}`, isSimulView),
    join: (id: number) => request<SimulView>(`/${id}/join`, {method: 'POST'}),
    leave: (id: number) => request<SimulView>(`/${id}/join`, {method: 'DELETE'}),
    start: (id: number) => request<SimulView>(`/${id}/start`, {method: 'POST'}),
    cancel: (id: number) => request<void>(`/${id}`, {method: 'DELETE'}),
    /** The host ends a running simul; the server draws every board still being played (task 45.17 B-6). */
    finish: (id: number) => request<SimulView>(`/${id}/finish`, {method: 'POST'}),
};
