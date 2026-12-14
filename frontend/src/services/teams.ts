// --- FILE: frontend/src/services/teams.ts ---
// Teams and the seasonal league (task 17.2).
// All requests go to /api/v1/teams (routes in src/api/teams.py, scoring rules — src/services/league.py). A season is
// a calendar month (UTC). Points are stored nowhere: the server computes them on request from the season's finished rated
// games between players of different teams. A player belongs to at most one team. The league table and the player's
// own team are checked on arrival against the shapes league.table and league.team_view build (task 48.16).

import {apiChecked, apiRequest} from './http';
import {arrayOf, isBoolean, isNumber, isString, nullable, shape} from './responseShape';
import type {Guard} from './responseShape';

/** League table row: team, member count, season points and rank. */
export interface LeagueRow {
    id: number;
    name: string;
    members: number;
    points: number;
    place: number;
}

/** League table for a season ("YYYY-MM"). */
export interface LeagueTable {
    season: string;
    teams: LeagueRow[];
}

/** Team: season points and each member's contribution; owner — the team's creator. */
export interface TeamView {
    id: number;
    name: string;
    season: string;
    points: number;
    /** username null - a child this viewer may not see (task 44.5). */
    members: { username: string | null; points: number; owner: boolean; hidden?: boolean }[];
}

/** Request to /api/v1/teams through the shared http.ts wrapper (token, JSON, errors). */
const call = <T>(path: string, init: RequestInit = {}) => apiRequest<T>(`/teams${path}`, init);

/** The league table (league.table): the season and every team's row with its place. */
export const isLeagueTable: Guard<LeagueTable> = shape<LeagueTable>({
    season: isString,
    teams: arrayOf(shape<LeagueRow>({id: isNumber, name: isString, members: isNumber, points: isNumber, place: isNumber})),
});

/** A member of a team: the name is null for a child this viewer may not see (kid_mode.mask_hidden_players). */
const isTeamMember: Guard<TeamView['members'][number]> = shape<TeamView['members'][number]>(
    {username: nullable(isString), points: isNumber, owner: isBoolean}, {hidden: isBoolean},
);

/** The player's own team (league.team_view) or null - they belong to none. */
export const isMyTeam: Guard<{ team: TeamView | null }> = shape<{ team: TeamView | null }>({
    team: nullable(shape<TeamView>({
        id: isNumber, name: isString, season: isString, points: isNumber, members: arrayOf(isTeamMember),
    })),
});

/** Team endpoints. The league table is open without sign-in; own team, creation, joining and leaving — with sign-in. */
export const teamsApi = {
    /** Current season table (the server also knows past ones via the season parameter, the client does not pass it). */
    league: () => apiChecked('/teams/league', isLeagueTable),
    /** The player's team; team = null — they belong to none. */
    mine: () => apiChecked('/teams/mine', isMyTeam),
    create: (name: string) => call<TeamView>('', {method: 'POST', body: JSON.stringify({name})}),
    join: (id: number) => call<TeamView>(`/${id}/join`, {method: 'POST'}),
    leave: () => call<{ team: null }>('/leave', {method: 'POST'}),
};
