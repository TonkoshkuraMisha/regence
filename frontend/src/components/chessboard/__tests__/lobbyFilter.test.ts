// Pure rules of the lobby filter (lobbyFilter.ts): category and rated/casual conditions, both field spellings of the
// game type, and the saved filter surviving broken or foreign localStorage values.

import {afterEach, describe, expect, it} from 'vitest';
import {
    isLobbyFilterActive, matchesLobbyFilter, NO_LOBBY_FILTER, readLobbyFilter, saveLobbyFilter,
} from '../lobbyFilter';

afterEach(() => localStorage.clear());

describe('matchesLobbyFilter', () => {
    it('no filter passes every row', () => {
        expect(matchesLobbyFilter({category: 'bullet', rated: false}, NO_LOBBY_FILTER)).toBe(true);
        expect(matchesLobbyFilter({}, NO_LOBBY_FILTER)).toBe(true);
    });

    it('the category must match the server one', () => {
        const blitz = {category: 'blitz', rated: 'all'} as const;
        expect(matchesLobbyFilter({category: 'blitz'}, blitz)).toBe(true);
        expect(matchesLobbyFilter({category: 'rapid'}, blitz)).toBe(false);
        expect(matchesLobbyFilter({}, blitz)).toBe(false);
    });

    it('rated/casual reads both `rated` (challenges) and `is_rated` (Live games)', () => {
        const casual = {category: 'all', rated: 'casual'} as const;
        const rated = {category: 'all', rated: 'rated'} as const;
        expect(matchesLobbyFilter({rated: false}, casual)).toBe(true);
        expect(matchesLobbyFilter({is_rated: false}, casual)).toBe(true);
        expect(matchesLobbyFilter({is_rated: true}, casual)).toBe(false);
        // A row that does not say it is casual is rated (the server default).
        expect(matchesLobbyFilter({}, rated)).toBe(true);
        expect(matchesLobbyFilter({rated: false}, rated)).toBe(false);
    });

    it('both conditions apply together', () => {
        const filter = {category: 'bullet', rated: 'casual'} as const;
        expect(matchesLobbyFilter({category: 'bullet', rated: false}, filter)).toBe(true);
        expect(matchesLobbyFilter({category: 'bullet', rated: true}, filter)).toBe(false);
        expect(matchesLobbyFilter({category: 'blitz', rated: false}, filter)).toBe(false);
    });
});

describe('the saved filter', () => {
    it('round-trips through localStorage', () => {
        saveLobbyFilter({category: 'rapid', rated: 'rated'});
        expect(readLobbyFilter()).toEqual({category: 'rapid', rated: 'rated'});
    });

    it('a broken or unknown value falls back to no filter', () => {
        localStorage.setItem('regence_lobby_filter', '{not json');
        expect(readLobbyFilter()).toEqual(NO_LOBBY_FILTER);
        localStorage.setItem('regence_lobby_filter', JSON.stringify({category: 'daily', rated: 'all'}));
        expect(readLobbyFilter()).toEqual(NO_LOBBY_FILTER);
    });

    it('is active only when something is narrowed', () => {
        expect(isLobbyFilterActive(NO_LOBBY_FILTER)).toBe(false);
        expect(isLobbyFilterActive({category: 'all', rated: 'casual'})).toBe(true);
    });
});
