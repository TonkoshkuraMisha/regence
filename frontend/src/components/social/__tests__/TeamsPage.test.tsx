// Teams and the league (task 17.2): the table, creating a team, your own team and leaving.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {setToken} from '../../../services/authToken';
import {setKidModeOn} from '../../../services/kidMode';
import {TeamsPage} from '../TeamsPage';

const LEAGUE = {season: '2026-11', teams: [{id: 1, name: 'Pawn Storm', members: 3, points: 9, place: 1}]};
const MINE = {id: 2, name: 'Kings of Rook', season: '2026-11', points: 6,
    members: [{username: 'player1', points: 6, owner: true}]};

beforeEach(() => setToken('jwt'));
afterEach(() => {
    setToken(null);
    setKidModeOn(false);
    vi.unstubAllGlobals();
});

describe('teams', () => {
    it('without a team: a table with "Join" and creating a team', async () => {
        let team: unknown = null;
        const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
            const u = String(url);
            if (init?.method === 'POST') team = MINE;
            const body = u.endsWith('/league') ? LEAGUE : u.endsWith('/mine') ? {team} : MINE;
            return {ok: true, status: 200, json: async () => body} as Response;
        });
        vi.stubGlobal('fetch', fetchMock);
        render(<MemoryRouter><TeamsPage/></MemoryRouter>);
        expect(await screen.findByTestId('league-table')).toHaveTextContent('Pawn Storm');
        expect(screen.getByText('League, season 2026-11')).toBeInTheDocument();
        expect(screen.getByTestId('join-1')).toBeInTheDocument();
        // A wide window: the league table beside one's own team, its rows compact (owner request 19.12).
        expect(screen.getByTestId('teams-body').className).toContain('xl:grid-cols-');
        expect(screen.getByTestId('league-table')).toHaveClass('data-table-compact');
        fireEvent.change(screen.getByTestId('team-name'), {target: {value: 'Kings of Rook'}});
        await act(async () => fireEvent.submit(screen.getByTestId('team-create')));
        const post = (fetchMock.mock.calls as unknown as [string, RequestInit][]).find(([, i]) => i?.method === 'POST')!;
        expect(JSON.parse(String(post[1].body))).toEqual({name: 'Kings of Rook'});
        expect(await screen.findByTestId('my-team')).toHaveTextContent('captain');
        expect(screen.queryByTestId('join-1')).toBeNull();
    });

    it('in kid mode a note replaces the creation form the server refuses; joining stays (task 39.171)', async () => {
        setKidModeOn(true);
        vi.stubGlobal('fetch', vi.fn(async (url: string) => {
            const body = String(url).endsWith('/league') ? LEAGUE : {team: null};
            return {ok: true, status: 200, json: async () => body} as Response;
        }));
        render(<MemoryRouter><TeamsPage/></MemoryRouter>);
        expect(await screen.findByTestId('team-create-kid-mode')).toHaveTextContent('Kid mode: you cannot create a team');
        expect(screen.queryByTestId('team-create')).toBeNull();
        expect(await screen.findByTestId('join-1')).toBeInTheDocument();
    });

    it("another team's name can be reported, one's own cannot (task 46.2)", async () => {
        const league = {season: '2026-11', teams: [...LEAGUE.teams, {id: 2, name: 'Kings of Rook', members: 1, points: 6, place: 2}]};
        const fetchMock = vi.fn(async (url: string) => {
            const u = String(url);
            const body = u.endsWith('/league') ? league : u.endsWith('/mine') ? {team: MINE} : {id: 7};
            return {ok: true, status: 200, json: async () => body} as Response;
        });
        vi.stubGlobal('fetch', fetchMock);
        render(<MemoryRouter><TeamsPage/></MemoryRouter>);
        await screen.findByTestId('my-team');
        expect(screen.getAllByTestId('text-report')).toHaveLength(1);
        fireEvent.click(screen.getByTestId('text-report'));
        await act(async () => fireEvent.click(screen.getByTestId('text-report-spam')));
        const post = (fetchMock.mock.calls as unknown as [string, RequestInit][]).find(([, i]) => i?.method === 'POST')!;
        expect(JSON.parse(String(post[1].body))).toEqual({subject: 'team:1', reason: 'spam'});
    });

    it('a broken league table is a message on the page, not a table drawn from it (task 48.16)', async () => {
        vi.stubGlobal('fetch', vi.fn(async (url: string) => {
            const body = String(url).endsWith('/league')
                ? {season: '2026-11', teams: [{...LEAGUE.teams[0], points: 'nine'}]} : {team: null};
            return {ok: true, status: 200, json: async () => body} as Response;
        }));
        render(<MemoryRouter><TeamsPage/></MemoryRouter>);
        expect(await screen.findByText(/The server sent an unexpected answer/)).toBeInTheDocument();
        expect(screen.queryByTestId('league-table')).toBeNull();
    });
});
